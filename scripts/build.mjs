import { execFileSync } from 'node:child_process';
import { copyFile, mkdir, mkdtemp, readFile, readdir, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

if (process.argv.length !== 3) {
  console.error('Usage: npm run build -- /path/to/plugin-open-platform');
  process.exit(1);
}

const root = fileURLToPath(new URL('../', import.meta.url));
const sdk = resolve(process.argv[2]);
const output = join(root, 'dist');
const manifest = JSON.parse(await readFile(join(root, 'phone', 'manifest.json'), 'utf8'));
const webPackage = 'home-cooking-' + manifest.version + '.mmpkg';
const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const stage = await mkdtemp(join(tmpdir(), 'memomind-home-cooking-'));
const phone = join(stage, 'phone');
const glasses = join(stage, 'home-cooking');
const glassOutput = join(stage, 'compiled');

try {
  await Promise.all([
    mkdir(join(phone, 'vendor'), { recursive: true }),
    mkdir(glasses),
    mkdir(join(stage, 'common')),
  ]);
  const webFiles = [
    'manifest.json', 'index.html', 'style.css', 'plugin.js', 'protocol.mjs',
    'recipes.mjs', 'recipes-expanded.mjs', 'HowToCook-UNLICENSE.txt',
  ];
  await Promise.all([
    ...webFiles.map(name => copyFile(join(root, 'phone', name), join(phone, name))),
    copyFile(join(root, 'LICENSE'), join(phone, 'LICENSE')),
    copyFile(join(root, 'docs', 'recipes.md'), join(phone, 'RECIPE-SOURCES.md')),
    copyFile(join(sdk, 'LICENSE'), join(phone, 'vendor', 'MEMOMIND-LICENSE.txt')),
    copyFile(join(sdk, 'PhoneSDK', 'examples', 'life-desk', 'vendor', 'gm-plugin-web-sdk.esm.js'),
      join(phone, 'vendor', 'gm-plugin-web-sdk.esm.js')),
    copyFile(join(sdk, 'GlassSDK', 'examples', 'common', 'call_ui.h'), join(stage, 'common', 'call_ui.h')),
    copyFile(join(root, 'glasses', 'manifest.json'), join(glasses, 'manifest.json')),
    copyFile(join(root, 'glasses', 'home-cooking.c'), join(glasses, 'home-cooking.c')),
  ]);
  execFileSync(process.execPath,
    [join(sdk, 'PhoneSDK', 'tools', 'build-mmpkg.mjs'), phone, join(stage, webPackage)],
    { stdio: 'inherit' });
  execFileSync(python, [
    join(sdk, 'GlassSDK', 'build.py'), 'build', '--project', glasses,
    '--source-root', stage, '--build-dir', glassOutput,
  ], { stdio: 'inherit' });

  const builtGlasses = join(glassOutput, 'home-cooking');
  const artifacts = ['home-cooking.gmp', 'home-cooking.review.json', 'home-cooking.review-source.enc'];
  const compiledFiles = await readdir(builtGlasses);
  if (!artifacts.every(name => compiledFiles.includes(name))) {
    throw new Error('GlassSDK did not produce the GMP and both review attachments.');
  }
  await mkdir(join(output, 'glasses'), { recursive: true });
  await Promise.all([
    copyFile(join(stage, webPackage), join(output, webPackage)),
    copyFile(join(glasses, 'manifest.json'), join(output, 'glasses', 'manifest.json')),
    ...artifacts.map(name => copyFile(join(builtGlasses, name), join(output, 'glasses', name))),
  ]);
  console.log('Phone package: ' + join(output, webPackage));
  console.log('Glasses package: ' + join(output, 'glasses', 'home-cooking.gmp'));
} finally {
  await rm(stage, { recursive: true, force: true });
}
