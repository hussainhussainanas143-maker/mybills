// Fills the placeholders in the two workflow files and writes them to n8n/dist/ (import THOSE into n8n).
// It reads your project .env automatically (SUPABASE_URL, SUPABASE_SERVICE_KEY, GEMINI_KEY, GEMINI_MODEL).
// Usage (from the project folder):  node n8n/configure.js
const fs = require('fs');
const path = require('path');

const env = {};
const envFile = path.join(__dirname, '..', '.env');
if (fs.existsSync(envFile)) {
  for (const line of fs.readFileSync(envFile, 'utf8').split(/\r?\n/)) {
    const m = /^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/.exec(line);
    if (m && !line.trim().startsWith('#')) env[m[1]] = m[2].replace(/^["']|["']$/g, '');
  }
}
const get = (k, d) => process.env[k] || env[k] || d;

const url = (get('SUPABASE_URL') || '').replace(/\/rest\/v1\/?$/, '').replace(/\/+$/, '');
const key = get('SUPABASE_SERVICE_KEY');
const gem = get('GEMINI_KEY');
const model = get('GEMINI_MODEL', 'gemini-flash-latest');
const missing = [['SUPABASE_URL', url], ['SUPABASE_SERVICE_KEY', key], ['GEMINI_KEY', gem]].filter(([, v]) => !v).map(([k]) => k);
if (missing.length) {
  console.error('Missing: ' + missing.join(', ') + '. Fill them in .env (same folder as bot.py) and run again.');
  process.exit(1);
}
if (!/^https:\/\/[a-z0-9]+\.supabase\.co$/.test(url)) console.warn('Warning: SUPABASE_URL looks unusual: ' + url);

const out = path.join(__dirname, 'dist');
fs.mkdirSync(out, { recursive: true });
for (const f of fs.readdirSync(__dirname).filter((x) => /^\d-.*\.json$/.test(x))) {
  const txt = fs.readFileSync(path.join(__dirname, f), 'utf8')
    .split('YOUR_SUPABASE_URL').join(url)
    .split('YOUR_SUPABASE_KEY').join(key)
    .split('YOUR_GEMINI_KEY').join(gem)
    .split('YOUR_MODEL').join(model);
  fs.writeFileSync(path.join(out, f), txt);
  console.log('wrote n8n/dist/' + f + '  (model: ' + model + ')');
}
console.log('\nImport the files from n8n/dist into n8n. They contain your keys: never upload or share that folder.');
