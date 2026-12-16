import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, "..");
const srcDir = path.join(frontendRoot, "src");

function collectSourceFiles(dir) {
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      files.push(...collectSourceFiles(fullPath));
    } else if (entry.isFile() && /\.(js|jsx)$/.test(entry.name)) {
      files.push(fullPath);
    }
  }
  return files;
}

test("no native window.confirm() calls remain anywhere in frontend/src", () => {
  const files = collectSourceFiles(srcDir);
  assert.ok(files.length > 0);
  for (const filePath of files) {
    const content = fs.readFileSync(filePath, "utf8");
    assert.equal(
      /\bwindow\.confirm\s*\(/.test(content),
      false,
      `Found unexpected window.confirm() in ${path.relative(frontendRoot, filePath)}`
    );
  }
});

test("ConfirmModal implements ARIA dialog semantics, error alert banner, async lock, and modalFocus integration", () => {
  const modalSource = fs.readFileSync(
    path.join(srcDir, "components", "ConfirmModal.jsx"),
    "utf8"
  );
  assert.match(modalSource, /role="dialog"/);
  assert.match(modalSource, /aria-modal="true"/);
  assert.match(modalSource, /aria-labelledby=/);
  assert.match(modalSource, /aria-describedby=/);
  assert.match(modalSource, /role="alert"/);
  assert.match(modalSource, /aria-busy=/);
  assert.match(modalSource, /getFocusableElements/);
  assert.match(modalSource, /getNextTabFocusTarget/);
  assert.match(modalSource, /restoreModalFocus/);
  assert.match(modalSource, /capturedFallbackRef/);
});

test("ReplaceConfirmModal wraps ConfirmModal and preserves Phase 4 props and warning semantics", () => {
  const replaceSource = fs.readFileSync(
    path.join(srcDir, "components", "ReplaceConfirmModal.jsx"),
    "utf8"
  );
  assert.match(replaceSource, /import ConfirmModal from "\.\/ConfirmModal\.jsx"/);
  assert.match(replaceSource, /isOpen/);
  assert.match(replaceSource, /isImporting/);
  assert.match(replaceSource, /topicCount/);
  assert.match(replaceSource, /courseCode/);
  assert.match(replaceSource, /onCancel/);
  assert.match(replaceSource, /onConfirm/);
  assert.match(replaceSource, /Yes, Replace Topics/);
});

test("CoursesPage and CourseDetailPage wire ConfirmModal with fallbackFocusRef and async error handling", () => {
  const coursesSource = fs.readFileSync(
    path.join(srcDir, "pages", "CoursesPage.jsx"),
    "utf8"
  );
  const detailSource = fs.readFileSync(
    path.join(srcDir, "pages", "CourseDetailPage.jsx"),
    "utf8"
  );

  for (const pageSource of [coursesSource, detailSource]) {
    assert.match(pageSource, /import ConfirmModal from "\.\.\/components\/ConfirmModal\.jsx"/);
    assert.match(pageSource, /<ConfirmModal[\s\S]*fallbackFocusRef=/);
    assert.match(pageSource, /errorMessage=\{deleteError\}/);
    assert.match(pageSource, /isConfirming=\{isDeleting\}/);
  }
});
