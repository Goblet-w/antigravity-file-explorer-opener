import esbuild from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const templatePath = path.join(__dirname, 'src', 'template.html');
const entryPath = path.join(__dirname, 'src', 'main.ts');
const outHtmlPath = path.resolve(__dirname, '..', 'dist', 'app.html');

const result = await esbuild.build({
  entryPoints: [entryPath],
  bundle: true,
  write: false,
  format: 'iife',
  minify: true,
  target: ['es2020'],
  platform: 'browser',
});

if (!result.outputFiles || result.outputFiles.length === 0) {
  throw new Error('esbuild produced no output');
}

const jsCode = result.outputFiles[0].text.replace(/<\/script/gi, '<\\/script');
const template = fs.readFileSync(templatePath, 'utf8');
if (!template.includes('/*__BUNDLE_JS__*/')) {
  throw new Error('Placeholder /*__BUNDLE_JS__*/ missing in template.html');
}

const finalHtml = template.replace('/*__BUNDLE_JS__*/', () => jsCode);
fs.mkdirSync(path.dirname(outHtmlPath), { recursive: true });
fs.writeFileSync(outHtmlPath, finalHtml, 'utf8');

const sizeKb = (Buffer.byteLength(finalHtml, 'utf8') / 1024).toFixed(2);
console.log(`Built self-contained MCP App HTML: ${outHtmlPath} (${sizeKb} KB)`);
