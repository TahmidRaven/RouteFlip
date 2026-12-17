'use strict';

const fs = require('node:fs');
const path = require('node:path');
const marker = '# RouteFlip: canonicalize portable extraction path';
const anchor = '\tExecWait "$INSTDIR\\${APP_EXECUTABLE_FILENAME} $R0" $0';

function normalizePortableTemplate(source) {
  if (source.includes(marker)) return source;
  if (source.split(anchor).length !== 2) throw new Error('Unrecognized portable launcher template; review the pinned builder before patching.');
  return source.replace(anchor, [
    `  ${marker}`,
    '  # Short TEMP aliases can disagree with Chromium file URLs and fail strict IPC checks.',
    '  System::Call \'kernel32::GetLongPathNameW(w "$INSTDIR", w .r1, i ${NSIS_MAX_STRLEN}) i .r2\'',
    '  ${If} $2 == 0',
    '    SetErrorLevel 1',
    '    Quit',
    '  ${EndIf}',
    '  ${If} $2 >= ${NSIS_MAX_STRLEN}',
    '    SetErrorLevel 1',
    '    Quit',
    '  ${EndIf}',
    '  StrCpy $INSTDIR $1',
    '  ExecWait \'"$INSTDIR\\${APP_EXECUTABLE_FILENAME}" $R0\' $0',
  ].join('\n'));
}

function fixPortablePaths(root) {
  const packageFile = require.resolve('app-builder-lib/package.json', { paths: [root] });
  const version = JSON.parse(fs.readFileSync(packageFile, 'utf8')).version;
  if (version !== '26.18.0') throw new Error('Portable path fix requires the reviewed electron-builder 26.18.0 template.');
  const filename = path.join(path.dirname(packageFile), 'templates', 'nsis', 'portable.nsi');
  const original = fs.readFileSync(filename, 'utf8');
  const updated = normalizePortableTemplate(original);
  if (updated !== original) fs.writeFileSync(filename, updated);
  console.log('Portable launcher uses a canonical, quoted Windows extraction path.');
}

module.exports = { normalizePortableTemplate, fixPortablePaths };
if (require.main === module) fixPortablePaths(path.resolve(__dirname, '..'));
