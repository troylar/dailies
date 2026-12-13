(() => {
  const dialog = document.querySelector('#lookup');
  const input = dialog.querySelector('input');
  const results = dialog.querySelector('.matches');
  const trigger = document.querySelector('button.lookup');
  const header = document.querySelector('.md-header__inner');
  header.append(trigger);
  trigger.hidden = false;
  function search() {
    const query = input.value.trim().toLowerCase();
    const terms = query.split(/\s+/);
    const hits = window.guideIndex.map(doc => {
      const title = doc.title.toLowerCase();
      const content = (title + ' ' + doc.text).toLowerCase();
      if (!query) return doc.location.includes('#') ? null : { doc, score: 1 };
      if (!terms.every(term => content.includes(term))) return null;
      const score = title === query ? 8 : title.includes(query) ? 5 : content.includes(query) ? 2 : 1;
      return { doc, score };
    }).filter(Boolean).sort((a, b) => b.score - a.score).slice(0, 16);
    results.replaceChildren();
    if (!hits.length) results.textContent = 'No matches. Try a command name or a shorter phrase.';
    hits.forEach(({ doc }) => {
      const link = document.createElement('a');
      link.href = doc.location || 'index.html';
      const title = document.createElement('strong');
      title.textContent = doc.title;
      const desc = document.createElement('span');
      desc.textContent = doc.text.slice(0, 140);
      link.append(title, desc);
      link.addEventListener('click', () => dialog.close());
      results.append(link);
    });
  }
  trigger.onclick = () => { search(); dialog.showModal(); input.focus(); input.select(); };
  input.oninput = search;
  input.onkeydown = event => {
    if (event.key === 'Enter' || event.key === 'ArrowDown') {
      event.preventDefault();
      const first = results.querySelector('a');
      if (first) event.key === 'Enter' ? first.click() : first.focus();
    }
  };
  results.onkeydown = event => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const next = event.key === 'ArrowDown' ? event.target.nextElementSibling : event.target.previousElementSibling;
      (next || input).focus();
    }
  };
  dialog.onclick = e => { if (e.target === dialog) dialog.close(); };
  document.addEventListener('keydown', e => {
    if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && !dialog.open) {
      e.preventDefault(); trigger.click();
    }
  });
  const article = document.querySelector('article.md-typeset');
  if (!article) return;
  article.querySelectorAll('img[src*="images/"]').forEach(img => {
    if (img.closest('a')) img.closest('a').title = 'Open full-size image';
  });
  if (location.pathname.split('/').pop().replace('index.html','')) return;
  const hero = article.querySelector('img[src$="show.png"]');
  if (!hero) return;
  const frame = hero.closest('p');
  const caption = frame.nextElementSibling;
  const views = [
    ['1', 'Tasks', 'show', 'Four tasks remain', 'Riley is working on stale drafts. The three client checks are still open. The estimate covers task work only.'],
    ['2', 'Steps', 'activity', 'Unit tests are running', 'One test run covers tasks 8 and 13. Six minutes have elapsed in step three of the factory workflow.'],
    ['3', 'Today', 'today', 'One task joined the plan', 'Nine open tasks plus one addition and six completions leave four. The team paused for 50 minutes.'],
    ['5', 'PRs', 'prs', 'The API change is still a draft', 'The web change has merged. Check the API pull request before announcing a release.'],
    ['7', 'Delivery', 'delivery', 'Two stages are confirmed', 'Planning and implementation are complete. Unit tests, review, QA and production remain.'],
    ['6', 'Attention', 'attention', 'Five items need attention', 'The cross-project queue includes a failed test, a stale session, a review, a QA wait and a handoff.']
  ];
  const tabs = document.createElement('div');
  tabs.className = 'view-switch';
  tabs.setAttribute('role','group');
  tabs.setAttribute('aria-label','Explore demo views');
  frame.before(tabs);
  frame.className = 'frame';
  caption.className = 'caption';
  caption.setAttribute('aria-live', 'polite');
  const base = hero.src;
  function choose(index) {
    const [key, name, file, title, description] = views[index];
    Array.from(tabs.children).forEach((button, i) => button.setAttribute('aria-pressed', String(i === index)));
    hero.src = new URL(file + '.png', base).href;
    hero.closest('a').href = hero.src;
    hero.alt = name + ' view. ' + title + '. ' + description;
    const heading = document.createElement('strong');
    heading.textContent = title + '. ';
    caption.replaceChildren(heading, description);
  }
  views.forEach(([key, name], index) => {
    const button = document.createElement('button');
    const shortcut = document.createElement('kbd');
    shortcut.textContent = key;
    button.append(shortcut, ' ' + name);
    button.type = 'button';
    button.onclick = () => choose(index);
    tabs.append(button);
  });
  choose(0);
  tabs.onkeydown = e => {
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    const current = Array.from(tabs.children).indexOf(e.target);
    const next = (current + views.length + (e.key === 'ArrowRight' ? 1 : -1)) % views.length;
    tabs.children[next].focus();
    choose(next);
  };
})();
