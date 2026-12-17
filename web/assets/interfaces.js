// All workbench providers use same-origin JSON. Reserved providers advertise availability.
const workspaceAPI = {
  async read(url, options) {
    const response = await fetch(url, {cache:'no-store', ...options});
    if (!response.ok) {
      const problem = await response.json().catch(() => ({}));
      throw Error(typeof problem.detail === 'string' ? problem.detail : '读取失败（'+response.status+'）');
    }
    return response.json();
  },
  contracts() { return this.read('/api/workbench/interfaces'); },
  decisions(task, version, after) {
    return this.read('/api/tasks/'+encodeURIComponent(task)+'/decisions?'+new URLSearchParams({version, after}));
  },
  visuals(task, version) {
    return this.read('/api/tasks/'+encodeURIComponent(task)+'/visuals?'+new URLSearchParams({version}));
  },
  invoke(operation, payload) {
    return this.read('/api/workbench/operations/'+encodeURIComponent(operation), {
      method:'POST', headers:{'Content-Type':'application/json','X-VisionLab':token}, body:JSON.stringify(payload)
    });
  }
};

async function researchAPI(path, payload, key) {
  const headers = {'X-VisionLab':token};
  const options = {headers, cache:'no-store', redirect:'error', mode:'same-origin'};
  if (payload !== undefined) {
    options.method='POST';
    headers['Content-Type']='application/json';
    options.body=JSON.stringify(payload);
  }
  if (key) headers['X-Model-Key']=key;
  const response=await fetch('/api/research'+path,options);
  if (!response.ok) {
    const detail = (await response.json().catch(()=>({}))).detail;
    if (response.status===403 && detail==='Invalid workbench token') throw Error('工作台会话已更新，请刷新页面。');
    if (response.status===404 && detail==='Not Found') throw Error('当前运行的是旧版服务，请退出后重新打开 start.command。');
    if (Array.isArray(detail)) throw Error(detail.map(e=>e.msg.replace('Value error, ','')).join(' · '));
    throw Error(typeof detail==='string' ? detail : '请求失败，请稍后重试。');
  }
  return (path.endsWith('/source') || path.endsWith('/report')) ? new TextDecoder('utf-8',{ignoreBOM:true}).decode(await response.arrayBuffer()) : response.json();
}
