import test from 'node:test';
import assert from 'node:assert/strict';
import { canConvertToPdf } from '../officeDocuments.js';

test('office documents of every family can be converted to PDF', () => {
  for (const path of ['report.docx', 'notes.ODT', 'dir/budget.xlsx', 'dir\\sheet.ods', 'talk.pptx', 'old.ppt']) {
    assert.equal(canConvertToPdf(path), true, path);
  }
});

test('PDFs, text, CSV and extensionless names are not offered the conversion', () => {
  for (const path of ['paper.pdf', 'main.tex', 'data.csv', 'README', '.docx', 'docx', '']) {
    assert.equal(canConvertToPdf(path), false, path);
  }
});

test('a dot in a folder name is not taken for the extension', () => {
  assert.equal(canConvertToPdf('v1.docx/notes'), false);
});
