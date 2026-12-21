// Domain-neutral, deterministic summaries. No model calls or implicit column semantics.
const measurements = (() => {
  const limit = 512 * 1024;
  const directions = {
    observe:'仅记录', high:'越高越好', low:'越低越好', range:'目标区间',
    gain:'变化量下限', cap:'变化量上限'
  };
  const decimal = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
  const numeric = text => decimal.test(text) && Number.isFinite(Number(text));
  const isChange = rule => ['gain','cap'].includes(rule.direction);

  // RFC 4180 quoting, including escaped quotes and embedded CRLF. Never coerce missing
  // cells to zero, or treat IDs as measures without an explicit selection.
  function parse(text) {
    if (new TextEncoder().encode(text).length > limit) throw Error('CSV 不能超过 512 KiB。');
    const records = [];
    let row = [], cell = '', quoted = false, closed = false;
    for (let i = text.charCodeAt(0) === 0xfeff ? 1 : 0; i <= text.length; i++) {
      const ch = text[i];
      if (quoted) {
        if (ch === undefined) throw Error('CSV 中有未闭合的双引号。');
        if (ch !== '"') cell += ch;
        else if (text[i+1] === '"') {cell += '"'; i++;}
        else {quoted = false; closed = true;}
      } else if (ch === ',' || ch === '\n' || ch === '\r' || ch === undefined) {
        if (ch === ',' || row.length || cell.trim() || closed) row.push(cell.trim());
        cell = ''; closed = false;
        if (ch !== ',') {
          if (row.length) records.push(row);
          row = [];
          if (ch === '\r' && text[i+1] === '\n') i++;
        }
      } else if (closed || (ch === '"' && cell)) {
        throw Error('CSV 的双引号格式有误，请检查第 '+(records.length+1)+' 条记录。');
      } else if (ch === '"') quoted = true;
      else cell += ch;
    }
    const [columns, ...rows] = records;
    if (!rows.length) throw Error('请提供列名和至少一行数据。');
    if (columns.includes('') || new Set(columns).size !== columns.length) throw Error('列名不能为空或重复。');
    const bad = rows.findIndex(r => r.length !== columns.length);
    if (bad >= 0) throw Error('第 '+(bad+1)+' 条数据的列数与表头不同。');
    const numbers = columns.filter((_, i) => rows.every(r => numeric(r[i])));
    return {columns, rows, numbers};
  }

  function observations(data,setup,rule,summary) {
    const {columns,rows}=data;
    const index=key=>columns.indexOf(key);
    const metric=index(rule.name), group=index(setup?.group), pair=index(setup?.pair);
    const baseline=new Map();
    if(pair>=0)for(const row of rows){
      if(row[group]===setup.baseline)baseline.set(row[pair],Number(row[metric]));
    }
    const items=[];
    rows.forEach((row,i)=>{
      if(setup&&row[group]!==setup.candidate)return;
      const label=pair>=0?row[pair]:String(i+1);
      const base=baseline.get(label), value=Number(row[metric]);
      const delta=base==null?null:value-base;
      const n=isChange(rule)?delta:value;
      const failed=rule.each && ((rule.min!=null&&n<rule.min)||(rule.max!=null&&n>rule.max));
      items.push({label,base,value,delta,failed});
    });
    // The backend uses decimal arithmetic. Don't attribute a failure to a row
    // when floating point display values cannot reproduce the frozen count.
    const checked=rule.each && summary.passed!=null && items.filter(row=>row.failed).length===summary.failures;
    if(checked)items.sort((a,b)=>Number(b.failed)-Number(a.failed));
    return {items,checked};
  }
  return {limit,directions,parse,observations};
})();
if (typeof module !== 'undefined') module.exports = measurements;
