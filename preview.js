(() => {
  const stage = document.querySelector('.product-stage');
  function syncPreview() {
    const zh = document.documentElement.lang === 'zh-CN';
    const test = stage.querySelector('#test-mode').checked;
    stage.querySelector('#test-output').textContent = test ? (zh ? '是' : 'Yes') : (zh ? '否' : 'No');
    stage.querySelector('#boot-output').textContent = stage.querySelector('input[name=boot]:checked').value;
    stage.querySelector('#end-output').textContent = stage.querySelector('select').value;
  }
  stage.addEventListener('change', syncPreview);
  new MutationObserver(syncPreview).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});
  for (const [button, tab] of [['to-terminal','tab-tui'],['to-gui','tab-gui']]) {
    document.getElementById(button).onclick = () => {
      const target = document.getElementById(tab);
      target.click();
      target.focus({preventScroll:true});
    };
  }
  syncPreview();
})();
