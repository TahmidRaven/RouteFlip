'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { normalizePortableTemplate } = require('./fix_portable_paths.cjs');

const original = '\tExecWait "$INSTDIR\\${APP_EXECUTABLE_FILENAME} $R0" $0';
test('portable launcher canonicalizes short paths and quotes the executable without losing arguments', () => {
  const result = normalizePortableTemplate(`Section\n${original}\nSectionEnd\n`);
  assert.match(result, /GetLongPathNameW/);
  assert.ok(result.includes('StrCpy $INSTDIR $1'));
  assert.ok(result.includes('ExecWait \'"$INSTDIR\\${APP_EXECUTABLE_FILENAME}" $R0\' $0'));
  assert.ok(result.includes('${If} $2 == 0'));
  assert.ok(result.includes('${If} $2 >= ${NSIS_MAX_STRLEN}'));
});
test('portable template patch is idempotent', () => {
  const once = normalizePortableTemplate(original);
  assert.equal(normalizePortableTemplate(once), once);
});
test('unreviewed or ambiguous templates are not modified', () => {
  assert.throws(() => normalizePortableTemplate('a different launcher'), /Unrecognized/);
  assert.throws(() => normalizePortableTemplate(original + '\n' + original), /Unrecognized/);
});
