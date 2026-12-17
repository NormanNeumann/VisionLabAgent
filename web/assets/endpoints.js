// Expand bases only in the form. The server and keychain use the exact final URL.
const endpoints = (() => {
  const defaults = {
    responses:'https://api.openai.com/v1',
    chat:'https://api.openai.com/v1',
    anthropic:'https://api.anthropic.com/v1',
    gemini:'https://generativelanguage.googleapis.com/v1beta'
  };
  const paths = {
    responses:'/responses', chat:'/chat/completions', anthropic:'/messages',
    gemini:'/models/{model}:generateContent'
  };

  // Match only the path, never the host. Preserve proxy prefixes and API versions.
  function split(address) {
    const value=address.trim().replace(/\/+$/,'');
    const start=value.indexOf('/', 'https://'.length);
    const path=start<0?'':value.slice(start);
    const suffix=path.match(/\/(?:chat\/completions|responses|messages|models\/[^/]+:generateContent)$/)?.[0];
    return {base:suffix?value.slice(0,-suffix.length):value,suffix};
  }

  function resolve(address, protocol, model, manual=false) {
    const value=address.trim();
    if(!/^https:\/\/[^/]/.test(value) || /[\\\s?#]/.test(value) || !URL.canParse(value)){
      throw Error('请填写 HTTPS 地址，不含空格、参数或片段。');
    }
    if(value.split('/')[2].includes('@'))throw Error('地址中不能包含账号或密码。');
    let result=value;
    if(!manual){
      const {base,suffix}=split(value);
      const path=paths[protocol];
      if(!path)throw Error('请选择 API 协议。');
      if(suffix && suffix!==path && !(protocol==='gemini' && suffix.startsWith('/models/'))){
        throw Error('接口路径与协议不符，请填写基础地址或切换协议。');
      }
      if(protocol==='gemini' && !model.trim())throw Error('填写模型标识后将生成 Gemini 请求地址。');
      let version='';
      if(/^https:\/\/api\.openai\.com$/i.test(base) && ['chat','responses'].includes(protocol))version='/v1';
      if(!/\/v\d+(?:beta|alpha)?$/.test(base)){
        if(protocol==='anthropic')version='/v1';
        if(protocol==='gemini')version='/v1beta';
      }
      result=base+version+path.replace('{model}',encodeURIComponent(model.trim()));
    }
    if(result.length>500)throw Error('完整请求地址不能超过 500 个字符。');
    return result;
  }
  return {defaults,split,resolve};
})();
if (typeof module !== 'undefined') module.exports = endpoints;
