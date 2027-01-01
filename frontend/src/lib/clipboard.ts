function legacyCopy(text: string, done: () => void, fail: () => void): void {
  const area = document.createElement("textarea");
  area.value = text;
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  try {
    document.execCommand("copy");
    done();
  } catch {
    fail();
  }
  document.body.removeChild(area);
}

export function copyWithNote(
  text: string,
  note: string,
  onNote: (note: string) => void,
): void {
  if (!text) {
    onNote("nothing to copy");
    return;
  }
  const done = () => onNote(note);
  const fail = () => onNote("copy failed - select the text manually");
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(() => legacyCopy(text, done, fail));
  } else {
    legacyCopy(text, done, fail);
  }
}
