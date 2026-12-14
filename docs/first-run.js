// Progressive enhancements. The Markdown is complete without JavaScript.
(() => {
  const article = document.querySelector('article.md-typeset');
  if (!article) return;

  function addCopy(code) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = 'Copy';
    button.setAttribute('aria-live', 'polite');
    button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(code.textContent);
        button.textContent = 'Copied';
      } catch {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        button.textContent = 'Selected';
      }
      setTimeout(() => { button.textContent = 'Copy'; }, 2000);
    };
    code.after(button);
  }

  const choose = article.querySelector('#choose-an-assistant');
  if (choose) {
    const tabs = document.createElement('div');
    tabs.className = 'view-switch';
    tabs.setAttribute('role', 'group');
    tabs.setAttribute('aria-label', 'Assistant for this walkthrough');
    const sample = document.createElement('div');
    sample.className = 'first-run';
    sample.setAttribute('aria-live', 'polite');
    const command = document.createElement('code');
    const label = document.createElement('strong');
    const path = document.createElement('small');
    sample.append(label, command, path);
    addCopy(command);
    choose.after(tabs, sample);

    const launch = Array.from(article.querySelectorAll('pre code')).find(
      el => el.textContent.trim() === 'dailies run APP-42 codex');
    const hint = launch.closest('.highlight').previousElementSibling;
    // Read provider names and paths from the guide's own directory table.
    const directory = article.querySelector('#project-files').nextElementSibling;
    directory.querySelectorAll('tbody tr').forEach(row => {
      const name = row.cells[0].textContent.trim();
      const id = row.cells[1].querySelector('code').textContent;
      const dir = row.cells[3].textContent.trim();
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = name;
      button.onclick = () => {
        for (const tab of tabs.children) tab.setAttribute('aria-pressed', String(tab === button));
        label.textContent = 'Preview files for ' + name;
        command.textContent = 'dailies init ' + id + ' --dry-run';
        path.textContent = dir + '/skills/dailies/SKILL.md';
        hint.textContent = 'In the same terminal, start ' + name + ' on the same issue.';
        launch.textContent = 'dailies run APP-42 ' + id;
      };
      tabs.append(button);
    });
    tabs.children[2].click();
  }

  if (article.querySelector('#whats-new-in-dailies')) {
    article.classList.add('editions');
    article.querySelectorAll('h2').forEach(heading => {
      if (!heading.textContent.includes(' · ')) return;
      const banner = document.createElement('div');
      banner.className = 'edition';
      const title = heading.nextElementSibling;
      heading.before(banner);
      banner.append(heading, title);
    });
    article.querySelectorAll('h3').forEach(heading => {
      const detail = heading.nextElementSibling;
      const command = detail.nextElementSibling;
      const links = command.nextElementSibling;
      const entry = document.createElement('section');
      entry.className = 'change';
      heading.before(entry);
      entry.append(heading, detail, command, links);
      addCopy(command.querySelector('code'));
    });
  }
})();
