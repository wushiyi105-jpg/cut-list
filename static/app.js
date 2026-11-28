(() => {
  const card = document.getElementById('selection-card');
  if (!card) return;

  function clearSelected() {
    document.querySelectorAll('.part.selected, .part-row.selected').forEach((node) => node.classList.remove('selected'));
    document.querySelectorAll('.part[aria-pressed="true"]').forEach((node) => node.setAttribute('aria-pressed', 'false'));
  }

  function selectPart(node) {
    const data = node.dataset;
    clearSelected();
    document.querySelectorAll(`[data-tag="${CSS.escape(data.tag)}"]`).forEach((match) => {
      match.classList.add('selected');
      if (match.classList.contains('part')) match.setAttribute('aria-pressed', 'true');
    });

    const eyebrow = document.createElement('span');
    eyebrow.className = 'eyebrow';
    eyebrow.textContent = '选中件号';

    const title = document.createElement('h3');
    title.textContent = data.tag;

    const body = document.createElement('p');
    body.textContent = `${data.part} · ${data.dims} mm · 纹向 ${data.grain} · 旋转 ${data.rotated}`;

    const where = document.createElement('small');
    where.textContent = `${data.sheet} · X ${data.x} / Y ${data.y}`;

    card.replaceChildren(eyebrow, title, body, where);
    card.classList.add('has-selection');
  }

  document.addEventListener('click', (event) => {
    const node = event.target.closest('.part, .part-row');
    if (node) selectPart(node);
  });

  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const node = event.target.closest('.part, .part-row');
    if (!node) return;
    event.preventDefault();
    selectPart(node);
  });
})();
