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
