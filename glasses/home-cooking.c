#include "../common/call_ui.h"
#include "gm_plugin_libc.h"

#define RECIPE_CHANNEL 0x4B52U
#define REPLY_CHANNEL 0x4B53U
#define MAX_STEPS 16U
#define MAX_TIMER_SECONDS 7200U
#define NOD_COOLDOWN_MS 1800U

enum { TIMER_IDLE, TIMER_RUNNING, TIMER_PAUSED, TIMER_DONE };

typedef struct {
    uint16_t seconds;
    char title[81];
    char body[241];
} step_t;

typedef struct {
    uint8_t count;
    bool use_nod;
    char name[97];
    step_t steps[MAX_STEPS];
} recipe_t;

static const gm_plugin_host_api_t *host;
static const gm_plugin_lvgl_api_t *ui;
static const gm_plugin_libc_extension_api_t *libc;
static example_call_ui_t call_ui;
static recipe_t recipe, incoming;
static gm_plugin_lvgl_obj_t *dish_label, *page_label, *title_label, *body_label;
static gm_plugin_lvgl_obj_t *timer_label, *controls_label;
static uint32_t recipe_id, timer_started, timer_ms, last_move;
static uint16_t shown_seconds;
static uint8_t step_index, timer_step, timer_mode;
static bool nod_enabled, redraw;

static uint16_t read_u16(const uint8_t *p)
{
    return (uint16_t)(p[0] | ((uint16_t)p[1] << 8U));
}

static bool read_text(const uint8_t *bytes, uint32_t size, uint32_t *offset,
                      char *dest, uint32_t capacity)
{
    if (*offset >= size) return false;
    uint32_t length = bytes[(*offset)++];
    if (length == 0U || length >= capacity || length > size - *offset)
        return false;
    for (uint32_t i = 0; i < length; ++i) {
        if (bytes[*offset + i] < 0x20U) return false;
    }
    libc->memcpy(dest, bytes + *offset, length);
    dest[length] = '\0';
    *offset += length;
    return true;
}

/* LOAD: version, opcode, nonce u32le, flags, count, LP name,
 * then count repetitions of seconds u16le, LP heading, LP instruction.
 * LP strings are one-byte length prefixed UTF-8. */
static bool decode_recipe(const uint8_t *bytes, uint32_t size)
{
    if (size < 10U || (bytes[6] & ~1U) != 0U ||
        bytes[7] == 0U || bytes[7] > MAX_STEPS)
        return false;
    incoming.use_nod = (bytes[6] & 1U) != 0U;
    incoming.count = bytes[7];
    uint32_t offset = 8U;
    if (!read_text(bytes, size, &offset, incoming.name, sizeof(incoming.name)))
        return false;
    for (uint8_t i = 0; i < incoming.count; ++i) {
        step_t *step = &incoming.steps[i];
        if (size - offset < 2U) return false;
        step->seconds = read_u16(bytes + offset);
        offset += 2U;
        if (step->seconds > MAX_TIMER_SECONDS ||
            !read_text(bytes, size, &offset, step->title, sizeof(step->title)) ||
            !read_text(bytes, size, &offset, step->body, sizeof(step->body)))
            return false;
    }
    return offset == size;
}

static void configure_nod(void)
{
    nod_enabled = false;
    if (host->imu_enable == NULL ||
        (host->capabilities & GM_PLUGIN_CAP_IMU_EVENTS) == 0U)
        return;
    if (host->imu_enable(recipe.use_nod ? GM_PLUGIN_IMU_ENABLE_GESTURES :
                       GM_PLUGIN_IMU_ENABLE_NONE) == GM_PLUGIN_OK)
        nod_enabled = recipe.use_nod;
}

static void receive_recipe(const uint8_t *bytes, uint32_t size)
{
    if (bytes == NULL || size < 6U || bytes[0] != 1U || bytes[1] != 1U)
        return;
    uint32_t id = read_u16(bytes + 2) | ((uint32_t)read_u16(bytes + 4) << 16U);
    uint8_t reply[] = {1U, 2U, bytes[2], bytes[3], bytes[4], bytes[5], 1U, 0U};
    if (id != 0U && decode_recipe(bytes, size)) {
        if (id != recipe_id) {
            libc->memcpy(&recipe, &incoming, sizeof(recipe));
            recipe_id = id;
            step_index = 0U;
            timer_mode = TIMER_IDLE;
            last_move = host->monotonic_ms();
            configure_nod();
            redraw = true;
        }
        reply[6] = 0U;
        reply[7] = nod_enabled;
    }
    (void)host->bt_send(REPLY_CHANNEL, reply, sizeof(reply));
}

static void refresh_timer(uint32_t now)
{
    char text[96];
    uint16_t seconds = 0U;
    if (timer_mode == TIMER_RUNNING) {
        uint32_t elapsed = now - timer_started;
        seconds = (uint16_t)((timer_ms - elapsed + 999U) / 1000U);
        if (!redraw && seconds == shown_seconds) return;
    } else if (!redraw) {
        return;
    }
    shown_seconds = seconds;
    if (timer_mode == TIMER_DONE) {
        libc->snprintf(text, sizeof(text), "第 %u 步 · 时间到", (unsigned)timer_step + 1U);
    } else if (timer_mode == TIMER_PAUSED || timer_mode == TIMER_RUNNING) {
        if (timer_mode == TIMER_PAUSED) seconds = (uint16_t)((timer_ms + 999U) / 1000U);
        libc->snprintf(text, sizeof(text), "第 %u 步 · %02u:%02u%s",
                       (unsigned)timer_step + 1U, (unsigned)seconds / 60U,
                       (unsigned)seconds % 60U, timer_mode == TIMER_PAUSED ? " · 已暂停" : "");
    } else if (step_index < recipe.count && recipe.steps[step_index].seconds > 0U) {
        seconds = recipe.steps[step_index].seconds;
        libc->snprintf(text, sizeof(text), "参考 %02u:%02u · 长按计时",
                       (unsigned)seconds / 60U, (unsigned)seconds % 60U);
    } else {
        text[0] = '\0';
    }
    ui->label_set_text(timer_label, text);
}

static void tick(void *context, uint32_t elapsed_ms)
{
    (void)context;
    (void)elapsed_ms;
    if (call_ui.redraw_pending) {
        call_ui.redraw_pending = false;
        redraw = true;
    }
    if (call_ui.active) return;
    uint32_t now = host->monotonic_ms();
    if (timer_mode == TIMER_RUNNING && now - timer_started >= timer_ms) {
        timer_mode = TIMER_DONE;
        redraw = true;
    }
    if (redraw) {
        char progress[24];
        progress[0] = '\0';
        if (recipe.count == 0U) {
            ui->label_set_text(dish_label, "家常菜谱");
            ui->label_set_text(title_label, "等待菜谱");
            ui->label_set_text(body_label, "在手机上选菜，点「开始做菜」。");
            ui->label_set_text(controls_label, "");
        } else if (step_index == recipe.count) {
            ui->label_set_text(dish_label, recipe.name);
            ui->label_set_text(title_label, "菜谱已读完");
            ui->label_set_text(body_label, "用完灶具后记得关火。");
            ui->label_set_text(controls_label, "双击 回看上一步");
        } else {
            libc->snprintf(progress, sizeof(progress), "%u / %u",
                           (unsigned)step_index + 1U, (unsigned)recipe.count);
            ui->label_set_text(dish_label, recipe.name);
            ui->label_set_text(title_label, recipe.steps[step_index].title);
            ui->label_set_text(body_label, recipe.steps[step_index].body);
            ui->label_set_text(controls_label, timer_mode == TIMER_RUNNING || timer_mode == TIMER_PAUSED ?
                "单击 下一步    双击 上一步    长按 暂停/继续" :
                nod_enabled ? "单击或点头 下一步    双击 上一步" : "单击 下一步    双击 上一步");
        }
        ui->label_set_text(page_label, progress);
    }
    refresh_timer(now);
    redraw = false;
}

static void move_step(bool forward, uint32_t now)
{
    if ((forward && step_index >= recipe.count) || (!forward && step_index == 0U))
        return;
    if (timer_mode == TIMER_DONE) timer_mode = TIMER_IDLE;
    if (forward) ++step_index;
    else --step_index;
    last_move = now;
    redraw = true;
}

static void toggle_timer(uint32_t now)
{
    if (timer_mode == TIMER_RUNNING) {
        uint32_t elapsed = now - timer_started;
        timer_mode = elapsed >= timer_ms ? TIMER_DONE : TIMER_PAUSED;
        timer_ms = elapsed >= timer_ms ? 0U : timer_ms - elapsed;
    } else if (timer_mode == TIMER_PAUSED) {
        timer_started = now;
        timer_mode = TIMER_RUNNING;
    } else if (step_index < recipe.count && recipe.steps[step_index].seconds != 0U) {
        timer_step = step_index;
        timer_ms = (uint32_t)recipe.steps[step_index].seconds * 1000U;
        timer_started = now;
        timer_mode = TIMER_RUNNING;
    }
    redraw = true;
}

static bool handle_event(void *context, const gm_plugin_event_t *event)
{
    (void)context;
    if (event == NULL || event->struct_size < sizeof(*event)) return false;
    if (event->type == GM_PLUGIN_EVENT_BT_MESSAGE && event->data.bt.channel == RECIPE_CHANNEL) {
        receive_recipe(event->data.bt.data, event->data.bt.length);
        return true;
    }
    if (call_ui.active || recipe.count == 0U) return false;
    uint32_t now = host->monotonic_ms();
    if (event->type == GM_PLUGIN_EVENT_IMU_GESTURE && nod_enabled &&
        event->data.imu_gesture.active && event->data.imu_gesture.gesture == GM_PLUGIN_IMU_GESTURE_NOD) {
        if (now - last_move >= NOD_COOLDOWN_MS) move_step(true, now);
        return true;
    }
    if (event->type != GM_PLUGIN_EVENT_BUTTON || event->data.button.button != GM_PLUGIN_BUTTON_PRIMARY)
        return false;
    switch (event->data.button.action) {
    case GM_PLUGIN_BUTTON_ACTION_SINGLE: move_step(true, now); return true;
    case GM_PLUGIN_BUTTON_ACTION_DOUBLE: move_step(false, now); return true;
    case GM_PLUGIN_BUTTON_ACTION_LONG: toggle_timer(now); return true;
    default: return false;
    }
}

static gm_plugin_lvgl_obj_t *label(gm_plugin_lvgl_obj_t *root, int16_t x, int16_t y,
                                  int16_t width, int16_t height, bool large, uint32_t color)
{
    gm_plugin_lvgl_obj_t *obj = ui->label_create(root);
    if (obj == NULL) return NULL;
    gm_plugin_lvgl_style_value_t font = {0};
    font.ptr = large ? ui->font_large : ui->font_default;
    ui->style_set(obj, GM_PLUGIN_LVGL_STYLE_TEXT_FONT, font, GM_PLUGIN_LVGL_SELECTOR_MAIN);
    ui->style_set(obj, GM_PLUGIN_LVGL_STYLE_TEXT_COLOR, gm_plugin_lvgl_style_color(color),
                  GM_PLUGIN_LVGL_SELECTOR_MAIN);
    ui->style_set(obj, GM_PLUGIN_LVGL_STYLE_TEXT_LINE_SPACE, gm_plugin_lvgl_style_number(4),
                  GM_PLUGIN_LVGL_SELECTOR_MAIN);
    ui->obj_set_pos(obj, x, y);
    ui->obj_set_size(obj, width, height);
    ui->label_set_long_mode(obj, GM_PLUGIN_LVGL_LABEL_WRAP);
    return obj;
}

static gm_plugin_result_t start(void *context)
{
    (void)context;
    gm_plugin_display_info_t display;
    gm_plugin_lvgl_obj_t *root = ui->root_get();
    if (root == NULL || host->display_get_info(&display) != GM_PLUGIN_OK ||
        display.width < 400U || display.height < 240U)
        return GM_PLUGIN_ENOTSUP;
    int16_t width = (int16_t)display.width;
    int16_t height = (int16_t)display.height;
    int16_t body_y = height / 3;
    int16_t timer_y = height - 87;
    dish_label = label(root, 26, 18, width - 162, 32, false, 0xB8B8B8U);
    page_label = label(root, width - 127, 18, 101, 32, false, 0xB8B8B8U);
    title_label = label(root, 26, 55, width - 52, 58, true, 0xFFFFFFU);
    body_label = label(root, 26, body_y, width - 52, timer_y - body_y, false, 0xF4F4F4U);
    timer_label = label(root, 26, timer_y, width - 52, 40, true, 0xFFFFFFU);
    controls_label = label(root, 26, height - 38, width - 52, 34, false, 0xB8B8B8U);
    if (dish_label == NULL || page_label == NULL || title_label == NULL ||
        body_label == NULL || timer_label == NULL || controls_label == NULL) {
        ui->obj_clean(root);
        return GM_PLUGIN_ENOMEM;
    }
    gm_plugin_result_t result = example_call_ui_start(&call_ui);
    if (result != GM_PLUGIN_OK) {
        example_call_ui_stop(&call_ui);
        ui->obj_clean(root);
        return result;
    }
    redraw = true;
    return GM_PLUGIN_OK;
}

static void resume(void *context)
{
    (void)context;
    configure_nod();
    last_move = host->monotonic_ms();
    redraw = true;
}

static void stop(void *context)
{
    (void)context;
    example_call_ui_stop(&call_ui);
    if (nod_enabled) (void)host->imu_enable(GM_PLUGIN_IMU_ENABLE_NONE);
    gm_plugin_lvgl_obj_t *root = ui->root_get();
    if (root != NULL) ui->obj_clean(root);
    recipe.count = 0U;
    recipe.use_nod = false;
    recipe_id = 0U;
    step_index = 0U;
    timer_mode = TIMER_IDLE;
    nod_enabled = false;
}

gm_plugin_result_t gm_plugin_entry(const gm_plugin_host_api_t *api,
                                  gm_plugin_descriptor_t *plugin)
{
    const gm_plugin_capabilities_t required = GM_PLUGIN_CAP_DISPLAY_BITMAP |
        GM_PLUGIN_CAP_BUTTON | GM_PLUGIN_CAP_BLUETOOTH;
    if (api == NULL || plugin == NULL || api->struct_size < GM_PLUGIN_HOST_API_MIN_SIZE ||
        plugin->struct_size < GM_PLUGIN_DESCRIPTOR_MIN_SIZE ||
        !GM_PLUGIN_VERSION_COMPATIBLE(api->abi_version, GM_PLUGIN_ABI_MIN_VERSION) ||
        (api->capabilities & required) != required || api->display_get_info == NULL ||
        api->bt_send == NULL || api->monotonic_ms == NULL || api->graphics.lvgl == NULL)
        return GM_PLUGIN_ENOTSUP;
    ui = api->graphics.lvgl;
    if (ui->struct_size < GM_PLUGIN_LVGL_API_MIN_SIZE ||
        !GM_PLUGIN_VERSION_COMPATIBLE(ui->api_version, GM_PLUGIN_LVGL_API_MIN_VERSION) ||
        ui->root_get == NULL || ui->label_create == NULL || ui->label_set_text == NULL ||
        ui->label_set_long_mode == NULL || ui->obj_set_pos == NULL || ui->obj_set_size == NULL ||
        ui->style_set == NULL || ui->obj_clean == NULL || ui->obj_add_flag == NULL ||
        ui->obj_clear_flag == NULL || ui->font_default == NULL || ui->font_large == NULL ||
        gm_plugin_libc_get(api, &libc) != GM_PLUGIN_OK || libc->memcpy == NULL ||
        libc->snprintf == NULL)
        return GM_PLUGIN_ENOTSUP;
    host = api;
    call_ui.host = api;
    plugin->abi_version = GM_PLUGIN_ABI_MIN_VERSION;
    plugin->on_start = start;
    plugin->on_resume = resume;
    plugin->on_loop = tick;
    plugin->on_event = handle_event;
    plugin->on_stop = stop;
    return GM_PLUGIN_OK;
}
