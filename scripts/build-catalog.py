"""Build the offline additions from cached, attributed recipe sources.

Dependencies: beautifulsoup4, markdown-it-py, mwparserfromhell,
opencc-python-reimplemented. Inputs are the pinned HowToCook directory,
the Chinese Wikibooks article dump, Recipe Harbour's recipes.json and
Open recipe corpus metadata and Polish text JSONL.
"""

import argparse
import bz2
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import random
import subprocess
import unicodedata
from urllib.parse import quote
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt
import mwparserfromhell
from opencc import OpenCC


HOW_REV = "58c1b9af7900a9489c340bca39ef94a9a62314b1"
CORPUS_REV = "86102603bac07d79b94bc35cba5b50346798cc09"
CORPUS = f"https://github.com/Rippy1911/open-recipe-corpus/tree/{CORPUS_REV}"
HARBOUR = "https://github.com/kart5137/Recipe-Harbour/tree/965a2b838f1c744897fd8739e6d1c66067f3325c/data"
CC = "https://creativecommons.org/licenses/by-sa/4.0/"
HOW = f"https://github.com/Anduin2017/HowToCook/blob/{HOW_REV}/dishes/"
OPENCC = OpenCC("t2s")
MARKDOWN = MarkdownIt("commonmark")
DELIMITER = "\n◇\n"
EXCLUDED = re.compile(
    r"生鸡|生猪|河豚|野生蘑菇|生食牡蛎|冷烟熏|月光酒|炸油|实验|食用色素|"
    r"raw (?:chicken|pork|milk|egg|oyster)|unpasteuri[sz]ed|cold.smok|"
    r"canning|home.canned|tincture|nalewka|konfitura|wędzenie|kiszenie|pasteryzacja",
    re.I,
)


def tidy(value):
    return re.sub(r"\s+", " ", value).strip()


def text_of(node):
    return tidy(node.get_text(" ", strip=True))


def soup(html):
    tree = BeautifulSoup(html, "html.parser")
    for node in tree.select("script, style, .mw-editsection, .reference, .toc, .thumb, figure"):
        node.decompose()
    return tree


def block_lines(nodes):
    lines = []
    for node in nodes:
        if node.name in ("ol", "ul"):
            for line in node.find_all("li", recursive=False):
                lines.append(text_of(line))
        elif node.name == "p":
            lines.extend(tidy(line) for line in node.get_text("\n" if node.br else " ").splitlines())
    return [line for line in lines if line]


def source_record(name, url, **extra):
    return dict(name=name, url=url, **extra)


def raw_recipe(name, category, label, ingredients, steps, source, portions="", aliases=""):
    return dict(name=name, category=category, aliases=aliases, version=dict(
        label=label, source=source, portions=portions, ingredients=ingredients, steps=steps,
    ))


HOW_CATEGORIES = {
    "vegetable_dish": "素菜", "meat_dish": "肉菜", "aquatic": "鱼虾", "soup": "汤羹",
    "staple": "主食", "breakfast": "主食", "dessert": "甜点", "drink": "饮品",
}


def classify(name, ingredients, fallback="素菜"):
    if re.search(r"豆腐|炒蛋|煎蛋|水蒸蛋|蒸蛋|蛋羹|炒鸡蛋|蛋卷|欧姆蛋", name):
        return "蛋豆腐"
    if re.search(r"汤(?!圆|匙|包|饭)|羹|炖汤", name):
        return "汤羹"
    if re.search(r"奶昔|冰沙|柠檬水|果汁|奶茶|咖啡|鸡尾酒", name):
        return "饮品"
    if re.search(r"蛋糕|饼干|布丁|曲奇|冰淇淋|甜点|慕斯|松露巧克力|冰糕|甜甜圈|果冻", name):
        return "甜点"
    if re.search(r"面包|吐司|馒头|花卷|炒饭|米饭|寿司|粥|面条|面疙瘩|意面|拌面|拉面|水饺|饺子|馄饨|披萨|千层面|三明治", name):
        return "主食"
    if re.search(r"鲜虾|大虾|鱼(?!香|露)|扇贝|蛤蜊|生蚝|龙虾|海鲜|鳕|鲑|鳟|螃蟹|鱿鱼", name):
        return "鱼虾"
    if re.search(r"鸡(?!蛋|尾|心果)|鸭(?!蛋)|鹅|猪|牛(?!油果|奶|乳)|羊(?!奶|肚菌)|排骨|培根|肉|火腿", name):
        return "肉菜"
    return fallback if fallback != "素菜" else (
        "肉菜" if re.search(r"鸡胸|鸡腿|猪肉|牛肉|羊肉|五花肉|培根|肉馅", " ".join(ingredients)) else fallback
    )


def how_to_cook(cache):
    root = cache / f"HowToCook-{HOW_REV}" / "dishes"
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root)
        category = HOW_CATEGORIES.get(relative.parts[0])
        if not category:
            continue
        markdown = path.read_text(encoding="utf-8")
        title = re.search(r"^# (.+?)的做法\s*$", markdown, re.M)
        if not title:
            continue
        name = tidy(title[1])
        sections = dict(zip(*[iter(re.split(r"^## (.+)\n", markdown, flags=re.M)[1:])] * 2))
        quantities = soup(MARKDOWN.render(sections.get("计算", "")))
        essentials = soup(MARKDOWN.render(sections.get("必备原料和工具", "")))
        ingredients = block_lines(quantities.find_all(["ul", "ol"], recursive=False))
        if not ingredients:
            ingredients = block_lines(essentials.find_all(["ul", "ol"], recursive=False))
        instructions = soup(MARKDOWN.render(sections.get("操作", "")))
        groups = [("", [])]
        for node in instructions.find_all(recursive=False):
            if node.name in ("h3", "h4"):
                groups.append((text_of(node), []))
            else:
                groups[-1][1].extend(block_lines([node]))
        # A recipe with subheadings can be a series of phases rather than alternative methods.
        alternatives = [group for group in groups[1:] if re.search(r"版本|做法[一二123]", group[0])]
        if len(alternatives) >= 2 and len(alternatives) == len(groups) - 1:
            options = [(label, groups[0][1] + steps) for label, steps in alternatives]
        else:
            options = [("家常做法", [step for _, steps in groups for step in steps])]
        portion = re.search(r"(?:默认|下述|以下|本菜谱|按照|以)?\s*([1-9一二两三四五六][–～~至-]?[1-9一二两三四五六]?)\s*人份", sections.get("计算", ""))
        source = source_record(
            "HowToCook", HOW + quote(relative.as_posix()), title=name,
            license="https://unlicense.org/", licenseName="Unlicense",
            changes="从原文整理食材和用量，并按眼镜屏幕拆分步骤。",
        )
        for label, steps in options:
            yield raw_recipe(name, classify(name, ingredients, category), label, ingredients, steps,
                             source, portion[1] + " 人份" if portion else "")


def wiki_text(value):
    # Remove media links before stripping wiki markup. Use the displayed alias
    # for links, preserving the surrounding measurements and instructions.
    value = re.sub(r"\[\[(?:File|Image|文件|檔案|Category|分類):[^\]]*\]\]", "", value, flags=re.I)
    value = re.sub(r"<ref\b[^>]*(?:/>|>.*?</ref>)", "", value, flags=re.I)
    return tidy(mwparserfromhell.parse(value).strip_code())


def chinese_dump(cache):
    path = cache / "wiki-zh.xml.bz2"
    if not path.exists():
        return
    with bz2.open(path, "rb") as dump:
        for _, page in ET.iterparse(dump, events=("end",)):
            if not page.tag.endswith("}page"):
                continue
            article_title = page.findtext("{*}title", "")
            name = article_title[3:]
            revision = page.find("{*}revision")
            page_id = page.findtext("{*}id")
            page.clear()
            if (not article_title.startswith(("食谱/", "食譜/")) or "/" in name
                    or revision is None):
                continue
            wikitext = revision.findtext("{*}text", "")
            rev_id = revision.findtext("{*}id")
            if not rev_id or wikitext.lstrip().lower().startswith("#redirect"):
                continue
            ingredients, steps = [], []
            active = None
            for line in wikitext.splitlines():
                heading = re.fullmatch(r"(={2,5})\s*(.*?)\s*\1", line.strip())
                if heading:
                    label = OPENCC.convert(wiki_text(heading[2]))
                    if re.search(r"食材|材料|用料|原料|食物材料|配料", label):
                        active = ingredients
                    elif re.search(r"步骤|做法|作法|煮法|制法|制作|烹[调饪]|操作|方法", label):
                        active = steps
                    elif len(heading[1]) <= 3:
                        active = None
                    continue
                if active is None or line.lstrip().startswith(("{{", "|", "}}", "[[File", "[[文件", "[[檔案", "<gallery")):
                    continue
                value = wiki_text(line.strip().lstrip("*#:;"))
                if value:
                    active.append(value)
            if len(ingredients) < 2 or len(steps) < 2:
                continue
            source = source_record(
                "中文维基教科书", f"https://zh.wikibooks.org/w/index.php?oldid={rev_id}", title=article_title,
                attribution="中文维基教科书条目贡献者",
                history=f"https://zh.wikibooks.org/w/index.php?curid={page_id}&action=history",
                license=CC, licenseName="CC BY-SA 4.0", changes="整理为简体食材清单和分步操作。",
            )
            yield raw_recipe(name, "", "维基教科书版", ingredients, steps, source)


def harbour_rows(cache):
    rows = json.loads((cache / "harbour.json").read_text())
    random.Random(20261209).shuffle(rows)
    categories = re.compile(r"sauce|dressing|beverage|preserve|condiment|canning|icing|cocktail", re.I)
    everyday = re.compile(
        r"chicken|pork|beef|eggplant|broccoli|tofu|cabbage|carrot|noodle|pasta|salmon|"
        r"shrimp|dumpling|pizza|curry|risotto|frittata|fried rice|biryani|soup|omelet|potato|"
        r"biscuit|bread|pancake|stew|taco|lasagna|meatball|lentil|apple|zucchini|mushroom",
        re.I,
    )
    east_asian = re.compile(r"chinese|japanese|korean|thai|vietnamese|malay|filipino|indonesian|taiwanese", re.I)
    candidates = []
    for row in rows:
        if row["lang"] != "en" or not row["revision_id"] or categories.search(row["category"]):
            continue
        name = row["title"]
        ingredients = [
            (group["name"] + ": " if group["name"] else "") + item["text"]
            for group in row["ingredient_groups"] for item in group["items"]
        ]
        steps = row["steps"]
        if (not 2 <= len(ingredients) <= 30 or not 2 <= len(steps) <= 13
                or len(" ".join(steps)) > 3700 or not all(isinstance(step, str) for step in steps)
                or EXCLUDED.search(" ".join([name, *ingredients, *steps]))
                or re.search(r"\b(?:version|recipe|variant) (?:[0-9]+|[IVX]+)\b|^how to|/", name, re.I)):
            continue
        source = source_record(
            "英文维基教科书", f'https://en.wikibooks.org/w/index.php?oldid={row["revision_id"]}',
            title=name, attribution="英文维基教科书条目贡献者", history=row["history_url"],
            license=CC, licenseName="CC BY-SA 4.0", collection=HARBOUR,
            changes="Recipe Harbour 从原文提取配方。MemoMind 菜库由英文机器翻译并拆分步骤。",
        )
        servings = row["servings"]
        portions = "–".join(dict.fromkeys(str(value) for value in servings)) + " 人份" if servings else ""
        candidate = raw_recipe(name, "", "维基教科书版", ingredients, steps, source, portions)
        rank = 0 if east_asian.search(" ".join([name, row["cuisine"] or "", *row["wiki_categories"]])) else (
            1 if everyday.search(name) else 2
        )
        candidates.append((rank, candidate))
    candidates.sort(key=lambda item: item[0])
    yield from (recipe for _, recipe in candidates[:600])


UNITS = {
    "g": "克", "kg": "千克", "ml": "毫升", "l": "升", "pcs": "个", "tsp": "茶匙",
    "tbsp": "汤匙", "pinch": "撮", "clove": "瓣", "slice": "片", "bunch": "把",
}


def corpus_rows(cache):
    metadata = {row["id"]: row for line in (cache / "world.jsonl").open() if (row := json.loads(line))}
    english = {row["id"]: row["name"] for line in (cache / "world-en.jsonl").open() if (row := json.loads(line))}
    for line in (cache / "world-pl.jsonl").open():
        row = json.loads(line)
        meta = metadata[row["id"]]
        origin = meta["provenance"]
        if (origin["source"] != "pl-wikibooks" or meta["dish_type"] in ("other", "drink", "preserve", "sauce")
                or row.get("machine_translated") or not origin.get("revision")
                or len(row["ingredients"]) != len(meta["ingredients"])
                or len(row["steps"]) != meta["step_count"]):
            continue
        name = row["name"]
        aliases = english.get(row["id"], "")
        if EXCLUDED.search(" ".join([name, aliases, *row["steps"]])):
            continue
        ingredients, amounts = [], []
        for item, amount in zip(row["ingredients"], meta["ingredients"]):
            quantity, unit = amount["qty"], amount["unit"]
            if unit == "to_taste":
                amounts.append("适量")
            elif quantity is not None and unit in UNITS:
                amounts.append(f"{quantity:g} {UNITS[unit]}")
            else:
                amounts.append("")
            ingredients.append(item["name"] + (" (" + item["note"] + ")" if item.get("note") else ""))
        category = {
            "soup": "汤羹", "cake": "甜点", "cookie": "甜点", "dessert": "甜点",
            "bread": "主食", "breakfast": "主食", "salad": "素菜",
        }.get(meta["dish_type"], "")
        source = source_record(
            "波兰语维基教科书", f'https://pl.wikibooks.org/w/index.php?oldid={origin["revision"]}',
            title=origin["title"], attribution=origin["attribution"], history=origin["history_url"],
            license=CC, licenseName="CC BY-SA 4.0", collection=CORPUS,
            changes="Open recipe corpus 从原文整理。MemoMind 菜库由波兰语机器翻译并拆分步骤。",
        )
        portions = f'{meta["servings"]:g} 人份' if meta.get("servings") else ""
        recipe = raw_recipe(name, category, "波兰语食谱版", ingredients, row["steps"], source, portions, aliases)
        recipe["amounts"] = amounts
        # The corpus often supplies a descriptive English name for traditional
        # dishes whose original short names translate ambiguously.
        description = re.fullmatch(r"(.+?)\s*\((.+)\)", aliases)
        if description and name.casefold() == description[1].casefold():
            recipe["displayName"] = description[2]
        elif description and name.casefold() == description[2].casefold():
            recipe["displayName"] = description[1]
        elif aliases and aliases.casefold() != name.casefold():
            recipe["displayName"] = aliases
        yield recipe


def translatable(recipe):
    version = recipe["version"]
    return [recipe["name"], *version["ingredients"], *version["steps"]]


def translate_request(language, lines):
    result = subprocess.run(
        ["curl", "-fsSL", "--max-time", "20", "--get",
         "https://translate.googleapis.com/translate_a/single",
         "--data", f"client=gtx&sl={language}&tl=zh-CN&dt=t",
         "--data-urlencode", "q=" + DELIMITER.join(lines)],
        capture_output=True, text=True,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    data = json.loads(result.stdout)
    translated = "".join(segment[0] or "" for segment in data[0])
    parts = [tidy(part) for part in translated.split("◇")]
    if len(parts) != len(lines) or not all(parts):
        if len(lines) == 1:
            raise ValueError("Invalid translated text")
        midpoint = len(lines) // 2
        return translate_request(language, lines[:midpoint]) + translate_request(language, lines[midpoint:])
    return parts


def cache_key(language, recipe):
    original = DELIMITER.join(translatable(recipe))
    return hashlib.sha256((language + "\0" + original).encode()).hexdigest()


def load_translation(cache, language, recipe):
    path = cache / "translations" / (cache_key(language, recipe) + ".json")
    if not path.exists():
        return None
    return json.loads(path.read_text())


def translate_batch(directory, language, batch):
    flattened = [line for recipe in batch for line in translatable(recipe)]
    try:
        translated = translate_request(language, flattened)
    except (RuntimeError, ValueError) as error:
        print(f"Translation batch skipped ({error})", flush=True)
        return 0
    offset = 0
    for recipe in batch:
        size = len(translatable(recipe))
        path = directory / (cache_key(language, recipe) + ".json")
        path.write_text(json.dumps(translated[offset:offset + size], ensure_ascii=False), encoding="utf-8")
        offset += size
    return len(batch)


def fetch_translations(cache, language, recipes):
    directory = cache / "translations"
    directory.mkdir(exist_ok=True)
    batches, batch, size = [], [], 0
    for recipe in recipes:
        if load_translation(cache, language, recipe) is not None:
            continue
        length = sum(len(quote(line)) + 14 for line in translatable(recipe))
        if batch and size + length > 4300:
            batches.append(batch)
            batch, size = [], 0
        batch.append(recipe)
        size += length
    if batch:
        batches.append(batch)
    print(f"Translating {sum(map(len, batches))} {language} recipes in {len(batches)} requests", flush=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        total = sum(pool.map(lambda group: translate_batch(directory, language, group), batches))
    print(f"Cached {total} translations", flush=True)


def numbers(value):
    value = unicodedata.normalize("NFKC", value).replace("⁄", "/").replace(",", ".")
    return Counter(re.findall(r"[0-9]+(?:[./][0-9]+)?", value))


def chinese_translation(cache, language, recipe):
    parts = load_translation(cache, language, recipe)
    original = translatable(recipe)
    if not parts or len(parts) != len(original):
        return None
    name, *body = parts
    if recipe.get("displayName"):
        title = load_translation(cache, "en", title_recipe(recipe["displayName"]))
        if title and len(title[0].encode()) <= 96 and re.search(r"[\u4e00-\u9fff]", title[0]):
            name = title[0]
    name = {
        "Simple Soup Dashi (Japanese Soup Stock)": "日式昆布柴鱼高汤",
        "Chinese Chews (Nut and Date Bars)": "坚果椰枣甜条",
        "Dinuguan (Pork Blood Stew)": "菲律宾猪血炖肉",
        "Awug": "印尼椰蓉蒸米糕",
        "Meat and Potatoes in Broth (Niku Jaga)": "日式土豆炖牛肉",
        "Telur Dadar": "印尼煎蛋饼",
        "Thai Grilled Chicken I": "泰式烤鸡",
        "Thai Grilled Chicken II": "泰式烤鸡",
        "Nigerian Puff Puff": "尼日利亚炸面团",
        "Szyszki": "焦糖米花球",
        "Chrzanica": "波兰烟肉辣根汤",
        "Zawijaniec": "西梅猪里脊卷",
    }.get(recipe["name"], name)
    if not re.search(r"[\u4e00-\u9fff]", name):
        return None
    version = recipe["version"]
    count = len(version["ingredients"])
    if any(numbers(before) - numbers(after) for before, after in zip(original[1:], body)):
        return None
    ingredients = body[:count]
    if "amounts" in recipe:
        ingredients = [" · ".join(filter(None, (item, amount))) for item, amount in zip(ingredients, recipe["amounts"])]
    aliases = " ".join(filter(None, (recipe["name"], recipe["aliases"])))
    return raw_recipe(name, recipe["category"], version["label"], ingredients, body[count:],
                      version["source"], version["portions"], aliases)


STEP_CUES = {
    "洗|去皮|擦干|去蒂|剥|切|拍|去骨": "处理食材",
    "将?烤箱预热|预热": "预热",
    "调|拌|混合|搅|腌|加盐|打蛋|打发": "混合调味",
    "炒|煎|热锅|锅中加油|烧热": "热锅烹制",
    "蒸|煮|焖|炖|烧开|沸|加水": "加热",
    "装盘|盛出|出锅|撒上|端上": "装盘",
}


def step_parts(body):
    # Split at full sentences first, retaining the entire instruction.
    # Reserve screen width for line breaks even when the packet could hold more.
    limit = 168
    clauses = re.findall(r"[^。；！？!?;]+[。；！？!?;]*|[。；！？!?;]+", body)
    parts, part = [], ""
    for clause in clauses:
        if len((part + clause).encode()) <= limit:
            part += clause
            continue
        if part.strip():
            parts.append(part.strip())
        part = ""
        for char in clause.lstrip():
            if len((part + char).encode()) > limit:
                cut = max(part.rfind("，"), part.rfind("、"), part.rfind(" "))
                if cut > len(part) // 2:
                    parts.append(part[:cut + 1].strip())
                    part = part[cut + 1:].lstrip()
                else:
                    parts.append(part.strip())
                    part = ""
            part += char
    if part.strip():
        parts.append(part.strip())
    return parts


def steps_for(lines):
    steps = []
    time = re.compile(r"(?<![\d.])(\d+)\s*(分钟|小时|秒)(?![\w～~-]|钟)")
    for number, line in enumerate(lines, 1):
        body = tidy(OPENCC.convert(line))
        body = re.sub(r"^\s*(?:\d+[.．、)）]|[①-⑳])\s*", "", body)
        if len(body) < 3:
            continue
        parts = step_parts(body)
        title = next((label for cue, label in STEP_CUES.items() if re.match(cue, body)), f"操作 {number}")
        durations = list(time.finditer(body))
        seconds = 0
        if len(durations) == 1 and len(parts) == 1 and re.search(r"煮|焖|蒸|烤|醒发|腌|静置|冷藏", body):
            amount, unit = durations[0].groups()
            seconds = int(amount) * {"小时": 3600, "分钟": 60, "秒": 1}[unit]
        for index, part in enumerate(parts):
            steps.append(dict(title=title if index == 0 else title + "（续）", body=part,
                              seconds=seconds if index == 0 and seconds <= 7200 else 0))
    return steps


SAME_DISH = {
    "蒸蛋": "鸡蛋羹", "蒸水蛋": "鸡蛋羹", "水蒸蛋": "鸡蛋羹",
    "微波炉蒸蛋": "鸡蛋羹", "小炒肉": "农家小炒肉",
    "徽派红烧肉": "红烧肉", "湖南家常红烧肉": "红烧肉",
    "老式锅包肉": "锅包肉", "白饭": "米饭", "煮米饭": "米饭",
    "泰式烤鸡一": "泰式烤鸡", "泰式烤鸡二": "泰式烤鸡",
}


def key(name):
    name = SAME_DISH.get(name, name)
    name = unicodedata.normalize("NFKC", OPENCC.convert(name)).lower()
    for before, after in (
        ("西红柿", "番茄"), ("马铃薯", "土豆"), ("洋芋", "土豆"), ("青瓜", "黄瓜"),
        ("炒鸡蛋", "炒蛋"), ("点心", "甜点"), ("咖哩", "咖喱"), ("乳酪", "奶酪"),
        ("芝士", "奶酪"), ("松花蛋", "皮蛋"), ("叫化鸡", "叫花鸡"), ("水蒸蛋", "鸡蛋羹"),
        ("biángbiáng", "biangbiang"),
    ):
        name = name.replace(before, after)
    name = re.sub(r"（[^）]*(?:版|做法|风味)）|\([^)]*(?:版|做法|风味)\)|(?:的做法|（续）)$", "", name)
    name = re.sub(r"\s+(?:[IVX]+|[1-9])$", "", name, flags=re.I)
    return re.sub(r"[^\w\u4e00-\u9fff]", "", name)


def normalize(recipe):
    version = recipe["version"]
    name = tidy(OPENCC.convert(recipe["name"])).strip("。·")
    ingredients = list(dict.fromkeys(tidy(OPENCC.convert(item)) for item in version["ingredients"] if tidy(item)))
    steps = steps_for(version["steps"])
    body = " ".join(step["body"] for step in steps)
    if (not 2 <= len(ingredients) <= 45 or not 2 <= len(steps) <= 16 or len(body) < 22
            or not name or len(name.encode()) > 96 or not re.search(r"[\u4e00-\u9fff]", name)
            or EXCLUDED.search(" ".join([name, *ingredients, body]))):
        return None
    return dict(
        name=name, aliases=recipe["aliases"], category=recipe["category"] or classify(name, ingredients),
        versions=[dict(version, ingredients=ingredients, steps=steps)],
    )


def load_base(plugin):
    code = f'import {{recipes}} from {json.dumps((plugin / "recipes.mjs").as_uri())}; console.log(JSON.stringify(recipes))'
    return json.loads(subprocess.check_output(["node", "--input-type=module", "-e", code], text=True))


def merge_catalog(base, candidates):
    catalog = {key(recipe["name"]): recipe for recipe in base}
    base_names = {recipe["name"] for recipe in base}
    base_sizes = {recipe["name"]: len(recipe["versions"]) for recipe in base}
    added = []
    stats = Counter()
    source_dish = {
        version["source"]["url"]: recipe["name"] for recipe in base for version in recipe["versions"]
    }
    for raw in candidates:
        recipe = normalize(raw)
        if not recipe:
            continue
        normalized = key(recipe["name"])
        version = recipe["versions"][0]
        if version["source"]["url"] in source_dish:
            continue
        existing = catalog.get(normalized)
        if existing:
            if any(
                other["source"]["url"] == version["source"]["url"] and (
                    existing["name"] in base_names or other["label"] == version["label"]
                )
                for other in existing["versions"]
            ):
                continue
            if any(other["steps"] == version["steps"] for other in existing["versions"]):
                continue
            if existing["name"] not in base_names:
                existing["aliases"] = " ".join(filter(None, (existing["aliases"], recipe["name"], recipe["aliases"])))
            if any(other["label"] == version["label"] for other in existing["versions"]):
                suffix = recipe["name"] if recipe["name"] != existing["name"] else version["source"]["name"]
                version["label"] += " · " + suffix
                count = sum(other["label"].startswith(version["label"]) for other in existing["versions"])
                if count:
                    version["label"] += f" {count + 1}"
            existing["versions"].append(version)
        else:
            catalog[normalized] = recipe
            added.append(recipe)
        stats[version["source"]["name"]] += 1
    variants = {
        recipe["name"]: recipe["versions"][base_sizes[recipe["name"]]:]
        for recipe in base if len(recipe["versions"]) > base_sizes[recipe["name"]]
    }
    return added, variants, stats


def title_recipe(name):
    return raw_recipe(name, "", "", [], [], {})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--translate", choices=["pl", "en", "pl-names"])
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    plugin = Path(__file__).resolve().parents[1] / "phone"
    if args.translate:
        if args.translate == "pl-names":
            names = dict.fromkeys(row["displayName"] for row in corpus_rows(args.cache) if row.get("displayName"))
            fetch_translations(args.cache, "en", (title_recipe(name) for name in names))
            return
        rows = corpus_rows(args.cache) if args.translate == "pl" else harbour_rows(args.cache)
        fetch_translations(args.cache, args.translate, rows)
        return
    base = load_base(plugin)
    polish = (chinese_translation(args.cache, "pl", recipe) for recipe in corpus_rows(args.cache))
    english = (chinese_translation(args.cache, "en", recipe) for recipe in harbour_rows(args.cache))
    candidates = [*how_to_cook(args.cache), *chinese_dump(args.cache)]
    candidates.extend(recipe for recipe in english if recipe)
    candidates.extend(recipe for recipe in polish if recipe)
    added, variants, stats = merge_catalog(base, candidates)
    print(f"{len(base) + len(added)} dishes, {sum(stats.values())} added versions: {dict(stats)}")
    if args.write:
        if len(base) + len(added) < 1000:
            raise SystemExit("The verified catalog must contain at least 1,000 distinct dishes.")
        target = plugin / "recipes-expanded.mjs"
        with target.open("w", encoding="utf-8") as file:
            file.write("// Generated by scripts/build-catalog.py. See docs/recipes.md for attribution.\n")
            file.write("export const addedRecipes = [\n")
            for recipe in added:
                file.write("  " + json.dumps(recipe, ensure_ascii=False, separators=(",", ":")) + ",\n")
            file.write("];\nexport const addedVariants = ")
            json.dump(variants, file, ensure_ascii=False, indent=2)
            file.write(";\n")


if __name__ == "__main__":
    main()
