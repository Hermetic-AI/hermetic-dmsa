import {h} from "../dom.js";
import {api,describeError} from "../api.js";
import {catalog} from "./gateway-catalog.js";

export const meta={title:"模型网关",group:"运维",description:"连接、验证与功能分配"};
const base="/api/gateway";
const stack=(...items)=>h("div",{class:"stack"},items);
const box=(title,...items)=>h("section",{class:"panel"},h("h2",{class:"panel-title"},title),items);
const select=items=>h("select",{class:"input"},items.map(([value,label])=>h("option",{value},label)));
const field=(label,input)=>h("label",{},label,input);
const num=value=>h("input",{class:"input",type:"number",value});
const row=(...items)=>h("div",{style:"display:flex;gap:10px;flex-wrap:wrap;align-items:center"},items);
const cols=(...items)=>h("div",{style:"display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:18px;align-items:start"},items);
const note=text=>h("p",{class:"panel-sub",style:"overflow-wrap:anywhere;white-space:pre-wrap"},text);

export async function render(){
  const root=stack(),main=stack(),notice=h("div",{role:"status"});
  let state=await api.get(base),tab=0;
  const name=id=>state.models.find(m=>m.id===id)?.model||"沿用原配置";
  const current=k=>state.history.find(r=>r.feature===k)?.model||0;
  function button(label,action,primary=false){
    return h("button",{class:"btn"+(primary?" btn-primary":""),async onclick(e){
      const el=e.currentTarget;el.disabled=true;notice.textContent="";
      try{await action()}catch(err){notice.textContent=describeError(err)}finally{el.disabled=false}
    }},label);
  }
  async function refresh(){state=await api.get(base);draw()}
  function register(candidate="",type="c"){
    const con=select(state.connections.map(k=>[k,k])),protocol=select([["openai","OpenAI 兼容"],["responses","OpenAI Responses"],["ollama","Ollama"],["anthropic","Anthropic Messages"],["gemini","Google Gemini"]]);
    const id=h("input",{class:"input",placeholder:"模型 ID 或部署名"}),kind=select([["chat","文本生成"],["embedding","向量嵌入"]]);
    const tokens=num(1024),dimension=num(1024),timeout=num(60),results=stack();
    function sync(){tokens.disabled=kind.value!=="chat";dimension.disabled=!tokens.disabled}
    id.value=candidate;
    if(type==="e")kind.value="embedding";
    kind.onchange=sync;sync();
    const spec=()=>({connection:con.value,protocol:protocol.value});
    const secret=h("input",{class:"input",type:"password",autocomplete:"new-password",placeholder:"仅在需要更新时输入"});
    con.onchange=protocol.onchange=()=>results.replaceChildren();
    main.replaceChildren(box("登记模型",cols(stack(field("已授权连接",con),field("协议",protocol),
      note("连接由服务端 DMSA_GATEWAY_<别名>_URL 与 _KEY 配置。OpenAI 地址包含 /v1，其他协议填写服务根地址。"),
      h("details",{},h("summary",{},"API Key · 系统凭据库"),note("仅适用于已开启 _KEYRING=1 的连接。保存会更新此连接全部模型使用的凭据。"),secret,button("保存连接密钥",async()=>{
        if(!con.value||!secret.value)return;
        const value=secret.value;secret.value="";
        await api.post(base+"/credential",{connection:con.value,secret:value});notice.textContent="已更新系统凭据";
      })),
      button("测试连接并获取模型列表",async()=>{
        const list=await api.post(base+"/discover",spec());
        const options=select(list.map(x=>[x,x]));
        results.replaceChildren(note("发现 "+list.length+" 个模型，仍需测试推理。"),options,button("填入模型 ID",()=>{id.value=options.value}));
      }),results),stack(field("模型 ID",id),field("能力",kind),field("输出 Token 上限",tokens),field("校验向量维度",dimension),field("超时（秒）",timeout))),
      row(button("取消",draw),button("保存到模型库",async()=>{
        await api.post(base+"/register",{...spec(),model:id.value.trim(),kind:kind.value,tokens:+tokens.value,dimension:+dimension.value,timeout:+timeout.value});
        await refresh();
      },true))));
  }
  function test(m){
    const chat=m.kind==="chat",messages=[],history=stack(),status=note("");
    const input=h("textarea",{class:"input",rows:5,placeholder:chat?"输入消息":"每行一条文本"});
    const sys=h("textarea",{class:"input",rows:2,placeholder:"可选系统提示词"});
    const preview=h("pre",{style:"white-space:pre-wrap;overflow-wrap:anywhere;max-height:300px;overflow:auto"});
    const request=()=>chat?{messages:[...(sys.value?[{role:"system",content:sys.value}]:[]),...messages,{role:"user",content:input.value}]}:{input:input.value.split("\n").filter(s=>s.trim())};
    input.oninput=sys.oninput=()=>{preview.textContent=JSON.stringify(request(),null,2)};
    main.replaceChildren(box(m.model+" · "+(chat?"多轮对话":"向量接口测试"),note("将发送至 "+m.connection+"，可能产生费用。测试内容不写入记忆。"),
      cols(stack(history,input,row(button("返回",refresh),button("清空",()=>{messages.length=0;history.replaceChildren();input.value=preview.textContent=status.textContent=""}),button(chat?"发送":"请求向量",async()=>{
        if(!input.value.trim())return;
        const body=request(),start=performance.now();
        status.textContent="调用中…";
        try{
          const result=await api.post(base+"/test/"+m.id,body);
          status.textContent="已通过 · "+Math.round(performance.now()-start)+" ms";
          if(chat){
            const user=body.messages.at(-1);messages.push(user,{role:"assistant",content:result});
            history.append(note("你　"+user.content),note("模型　"+result));input.value="";
          }else history.replaceChildren(note(result.length+" 条 · "+result[0].length+" 维"),note(JSON.stringify(result.slice(0,4).map(v=>v.slice(0,8)))));
          state=await api.get(base)
        }catch(err){status.textContent="调用失败";throw err}
      },true)),status),stack(chat?field("系统提示词",sys):note("按登记维度验证，预览前四条向量的前八项。"),note("网关请求 JSON"),preview))));
  }
  function publish(k,id){
    const version=state.history[0]?.version||0;
    main.replaceChildren(box("确认发布 · "+state.features[k],note(name(current(k))+" → "+name(id)),
      note("将影响共享此网关库的全部进程。普通功能下次调用生效，横评仅影响新建的 @gateway 实验。恢复原配置可能仍调用旧服务。"),
      row(button("取消",draw),button("确认发布",async()=>{await api.post(base+"/publish",{feature:k,model:id,base:version});await refresh()},true))));
  }
  function draw(){
    root.replaceChildren(row(button("① 模型库",()=>{tab=0;return refresh()},!tab),button("② 功能分配",()=>{tab=1;return refresh()},!!tab),button("刷新",refresh),note("版本 v"+(state.history[0]?.version||0))),notice,main);
    if(!tab){
      const models=stack();
      const detail=stack();
      function pick(m){
        const refs=Object.keys(state.features).filter(k=>current(k)===m.id);
        detail.replaceChildren(box(m.model,note(m.connection+" · "+m.protocol+" · "+m.timeout+" 秒"),note(m.kind==="chat"?"文本生成 · "+m.tokens+" tokens":"向量嵌入 · "+m.dimension+" 维"),note(m.tested?"已通过一次推理测试":"待验证"),note("使用功能　"+(refs.map(k=>state.features[k]).join("、")||"未分配")),button("测试调用",()=>test(m),true)));
      }
      for(const m of state.models)models.append(button(m.model+" · "+m.connection,()=>pick(m)));
      if(state.models.length)pick(state.models.at(-1));else models.append(note("尚无模型。先配置连接，再登记模型。"));
      main.replaceChildren(cols(box("模型库",button("＋ 登记模型",()=>register(),true),models),detail));return;
    }
    const task=select(catalog.map(t=>[t.id,t.group+" · "+t.title]));
    const suggestions=stack();
    task.onchange=()=>{
      const t=catalog.find(x=>x.id===task.value);
      suggestions.replaceChildren(note(t.why),note(state.features[t.id]?"支持下方分配":"仅选型参考，尚未接管此功能"),
        ...t.items.map(([id,tag,,type,url,reason])=>{
          const existing=state.models.find(m=>m.model===id);
          return stack(row(h("b",{},id),note(tag),url?h("a",{href:url+id,target:"_blank",rel:"noreferrer"},"官方资料 ↗"):null,
            existing?button("测试",()=>test(existing)):["c","e"].includes(type)?button("预填登记",()=>register(id,type)):null),note(reason));
        }));
    };
    task.onchange();
    main.replaceChildren(note("仅列出已接入的功能。分配不自动开启模型权限或修改现有业务开关。"),cols(Object.entries(state.features).map(([k,title])=>{
      const target=select([[0,"沿用原配置"],...state.models.filter(m=>m.kind==="chat"&&m.tested).map(m=>[m.id,m.model+" · "+m.connection])]);
      target.value=String(current(k));
      const receipt=state.receipts.find(r=>r.feature===k);
      return box(title,note(k.startsWith("eval.")?"新建实验在对应模型栏填 @gateway，创建时锁定配置。":k==="gradient.fusion"?"推荐 GPT-5.4 mini 合并多条约束，复杂冲突可对照 GPT-5.4。":"推荐 GPT-5.4 nano 生成短说明，本机可试 Qwen3 4B。"),note("候选未经本项目实测。当前使用　"+name(current(k))),target,button("预览变更",()=>publish(k,+target.value),true),note(receipt?"最近回执 v"+receipt.version+" · "+(receipt.ok?"成功":"失败")+" · "+new Date(receipt.ts*1000).toLocaleString():"暂无网关业务调用"));
    })),box("发布记录",state.history.map((r,i)=>row(note("v"+r.version+" · "+state.features[r.feature]+" · "+name(r.model)),button("恢复此前分配",()=>publish(r.feature,state.history.slice(i+1).find(a=>a.feature===r.feature)?.model||0))))));
    main.append(box("按任务推荐 · 非实测排名",task,suggestions,note("official_score: null · 本地代理指标")));
  }
  draw();return root;
}
