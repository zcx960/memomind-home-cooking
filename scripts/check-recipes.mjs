import assert from 'node:assert/strict';
import { categories, recipes } from '../phone/recipes.mjs';
import { addedRecipes, addedVariants } from '../phone/recipes-expanded.mjs';
import { encodeRecipe, parseAck, RECIPE_CHANNEL, REPLY_CHANNEL } from '../phone/protocol.mjs';
import { readFileSync } from 'node:fs';

const all = [...recipes, ...addedRecipes];
const names = new Set(all.map(recipe => recipe.name));
const validCategories = new Set([...categories, '甜点', '饮品']);
assert.equal(names.size, all.length, 'Dish names must be unique.');
assert.ok(names.size >= 1000, 'The catalog must have at least 1,000 dishes.');
assert.ok(Object.keys(addedVariants).every(name => recipes.some(recipe => recipe.name === name)));

const manifest = path => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const phone = manifest('../phone/manifest.json');
const glass = manifest('../glasses/manifest.json');
assert.equal(phone.deviceRequirements.requiredPluginId, glass.id);
assert.deepEqual(phone.deviceRequirements.protocols.map(({ id, minVersion }) => ({ id, version: minVersion })),
  glass.provides.protocols);
assert.deepEqual(phone.permissions.find(({ name }) => name === 'device.messaging').scope.channels,
  [RECIPE_CHANNEL, REPLY_CHANNEL]);
assert.deepEqual(parseAck(Uint8Array.of(1, 2, 1, 0, 0, 0, 0, 1)), { nonce: 1, status: 0, nod: true });

let count = 0;
let multiple = 0;
for (const recipe of all) {
  assert.ok(validCategories.has(recipe.category), recipe.name);
  const versions = [...recipe.versions, ...(addedVariants[recipe.name] ?? [])];
  assert.ok(versions.length > 0, recipe.name);
  if (versions.length > 1) multiple++;
  assert.equal(new Set(versions.map(({ label }) => label)).size, versions.length, recipe.name);
  for (const { label, source, ingredients, steps } of versions) {
    assert.ok(label, recipe.name);
    assert.ok(ingredients.length && ingredients.every(item => typeof item === 'string' && item.trim()), recipe.name);
    const original = new URL(source.url);
    assert.equal(original.protocol, 'https:', recipe.name);
    if (original.hostname.endsWith('.wikibooks.org')) {
      assert.ok(original.searchParams.has('oldid') && source.attribution && source.history && source.changes,
        recipe.name);
      assert.equal(source.license, 'https://creativecommons.org/licenses/by-sa/4.0/', recipe.name);
    }
    const payload = encodeRecipe(recipe.name, steps, 1, true);
    assert.equal(payload[7], steps.length, recipe.name);
    count++;
  }
}
console.log(all.length + ' dishes · ' + count + ' recipes · ' + multiple + ' dishes with multiple versions');
