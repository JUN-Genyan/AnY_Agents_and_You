// Isolated VM tests exercise slices of source with stubbed browser APIs.
// The full boot test imports the actual ES module graph.
const fs = require('node:fs');
const read = file => fs.readFileSync('static/' + file, 'utf8');
const parts = {
  'connections.js': ['device-pairing', 'host-connections', 'contacts'],
  'harness-ui.js': ['help-popover', 'theme-i18n', 'harness-models', 'inspector-tabs', 'composer-bar', 'settings-center'],
  'guide-center.js': ['guide-content', 'guide-steps']
};
module.exports = file => {
  if (file.endsWith('.css'))
    return Array.from(read(file).matchAll(/@import url\('\.\/(.*?)'\)/g), m => read(m[1])).join('\n');
  const files = (parts[file] || []).map(name => 'app/' + name + '.js');
  files.push(file);
  return files.map(read).join('\n').replace(/^(?:import |export ).*$/gm, '');
};
