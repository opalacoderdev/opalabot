// Office documents the explorer can turn into a PDF with the user's
// LibreOffice (`/api/office/convert`, opalabot/office_converter.py). The list
// is the backend's input families minus CSV, which opens as text.
const PDF_CONVERTIBLE_EXTENSIONS = new Set([
  'doc', 'docx', 'docm', 'odt', 'rtf',
  'xls', 'xlsx', 'xlsm', 'ods',
  'ppt', 'pptx', 'pps', 'ppsx', 'odp',
]);

const extensionOf = (filePath) => {
  const name = String(filePath || '').replace(/\\/g, '/').split('/').pop();
  const dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
};

export function canConvertToPdf(filePath) {
  return PDF_CONVERTIBLE_EXTENSIONS.has(extensionOf(filePath));
}
