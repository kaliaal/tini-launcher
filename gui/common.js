// Shared by every page: the menu's Exit link and a tiny DOM helper.

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') node.className = value;
    else if (key === 'dataset') Object.assign(node.dataset, value);
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child == null) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

window.addEventListener('DOMContentLoaded', () => {
  const exit = document.getElementById('exitLink');
  if (exit) {
    exit.addEventListener('click', (e) => {
      e.preventDefault();
      window.tini.quit();
    });
  }
});
