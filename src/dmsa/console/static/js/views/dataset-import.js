import { h, replace } from "../dom.js";
import { icon } from "../icons.js";
import { canWrite } from "../store.js";
import { openDrawer, openDialog, closeDrawer } from "../components/drawer.js";
import { button, code, field, input, isPreviewMode, option, target, failure } from "./experiment-contracts.js";
import { readDemoState, writeDemoState } from "./experiment-preview.js";
import { keys, presets, extract } from "./dataset-formats.js";

const fh = "FH 差旅原始文件 · arcs.jsonl";
const labels = ["唯一题号", "历史对话数组", "评测问题", "参考答案", "题目类别"];
const example = {
  case_id: "seat-01", sessions: [[{role: "user", content: "我坐飞机喜欢靠窗。"}]],
  query: "我喜欢坐哪里？", ground_truth: "靠窗", category: "座位偏好",
};
const hint = (text) => h("small", {class:"muted"}, text);
function template() {
  return h("a", {class:"link", download:"memory-example.jsonl",
    href:"data:application/octet-stream;charset=utf-8," + encodeURIComponent(JSON.stringify(example) + "\n")},
    "下载标准样例");
}

export function helpButton() {
  return button("?", () => openDialog({
    title:"数据集导入指南",
    body:h("div",{class:"stack ds-guide"},
      h("strong",{},"一次导入，重复使用同一套题"),
      h("div",{},"① 选文件或填路径 → ② 核对格式与前三题 → ③ 保存。评测集是你的题库，本地清单是可浏览的已有文件。切片是固定了内容和顺序的一组题。"),
      h("div",{},"导入副本会把文件发送给当前控制台，保存转换后的题目到本机横评数据库。移动原文件也能使用。请先脱敏。引用路径只记录地址和映射，之后创建切片时才保存题目。"),
      h("strong",{},"文件格式和题目格式有什么区别？"),
      h("div",{},"UTF-8 JSON 可以是一条对象或一组对象，JSONL 每行一个对象。Excel、CSV、Parquet 和压缩包需先转换。数据集名称只用于显示。"),
      h("div",{},"标准格式每条一题。字段映射告诉系统去哪找数据，例如 $.question 表示用原记录的 question 字段作为评测问题。$ 表示整条记录。"),
      code(example), template(),
      h("strong",{},"差旅文件怎么选？"),
      h("div",{},"选择 FH 目录里的 arcs.jsonl，别选 manifest.json 或 splits 下的索引。先用 dev 调试，train 用于开发，test 留作检验。每道有答案的探针生成一题，对话只取用户和助手正文。"),
      h("div",{},"优先使用 expected_answer，否则合并 expected_reply_contains 作为参考文本。关键词仅供近似问答评分。无探针、无参考答案的记录会列出跳过数。这里不评删除、拒绝或工具执行是否正确。"),
      h("strong",{},"其他数据集怎么选？"),
      h("div",{},"已转好的 FH 和 LongMemEval 使用相同的五个字段。LoCoMo 和 BEAM 要先整理成每条一个问题、唯一题号、对话数组。展开映射可核对原字段名。"),
      h("div",{},"保存后在详情页选「发起对比」。大文件可引用路径，再到「切片管理」建切片。导入本身不会调用模型或开始评测。")),
    footer:close=>[button("知道了", close, true)],
  }), false, {class:"btn ds-help", title:"导入指南", "aria-label":"查看数据集导入指南"});
}

function summary(result) {
  const travel = result.format === "fh";
  return h("div",{class:"stack"},
    h("div",{class:"ds-ok"}, icon("check",{size:16}),
      result.total_cases ? "校验通过 · 可导入 " + result.total_cases + " 题" : "前 " + result.items.length + " 题预览通过"),
    travel ? h("div",{class:"ds-note"},
      "共 " + result.records + " 条旅程，其他分组 " + result.other_split + " 条，无探针 " + result.no_probe +
      " 条。跳过 " + result.no_answer + " 道无答案题。" + result.keyword_cases + " 道使用关键词作近似参考。") : null,
    result.items.map((row,i)=>h("details", {class:"ds-sample", open:i===0},
      h("summary",{},row.case_id + " · " + row.query),
      h("div",{}, "参考答案　", typeof row.ground_truth === "string" ? row.ground_truth : JSON.stringify(row.ground_truth)),
      hint("类别　" + row.category),
      h("details",{},h("summary",{},"查看标准字段与对话"),code(row)))) );
}

function localPreview(data) {
  const rows = data.filename.toLowerCase().endsWith(".jsonl")
    ? data.content.split(/\r?\n/).filter(s=>s.trim()).slice(0,3).map(s=>JSON.parse(s)) : JSON.parse(data.content);
  const items = (Array.isArray(rows) ? rows : [rows]).slice(0,3).map(row =>
    Object.fromEntries(keys.map(k=>[k,extract(row,data.field_mapping[k])])));
  if (!items.length || items.some(x=>!Array.isArray(x.sessions) || keys.some(k=>x[k]==null)))
    throw Error("请检查映射。FH 原始文件请退出交互预览后导入。");
  return {items};
}

export function register(ctx,c,path="") {
  const demo = isPreviewMode(ctx), allowed = demo || canWrite();
  let reference = !!path, checked = null, busy = false, autoName = "";
  const name = input("",{placeholder:"例如 差旅偏好 · 开发集",required:true});
  const source = input(path,{placeholder:"例如 datasets/travel/questions.jsonl",oninput:reset});
  const picker = input("",{type:"file",accept:".json,.jsonl",class:"ds-file","aria-label":"选择数据文件"});
  const fileLabel = h("strong",{},"选择 JSON 或 JSONL 文件");
  const fileBox = h("label",{class:"ds-pick"},picker,icon("upload",{size:23}),fileLabel,
    hint("UTF-8 · 最大 32 MiB · " + (demo?"只在本标签页处理":"点击校验后发送到当前控制台")));
  const preset = h("select",{class:"select",onchange:applyFormat},option(fh,fh),Object.keys(presets).map(x=>option(x,x)));
  preset.value = "标准格式";
  const part = h("select",{class:"select",onchange:reset},
    option("dev","dev · 开发验证"), option("train","train · 开发训练"),option("test","test · 测试"),
    option("all","全部分组 · 含未分组记录"));
  const fields = keys.map(k=>input("$."+k,{class:"input mono",oninput:reset}));
  const mapping = h("details",{class:"ds-map"},
    h("summary",{},"查看或调整字段映射 · 5 项"),
    hint("例如 $.question 表示读取每道题的 question 字段。"),
    h("div",{class:"form-grid"},fields.map((f,i)=>field(labels[i]+" · "+keys[i],f))));
  const subset = field("差旅分组",part,"只导入当前分组中有参考答案的探针。未分组的文件选「全部分组」。");
  const formatHint = h("div",{class:"muted"});
  const modes = h("div",{class:"ds-modes"});
  const where = h("div"), pane = h("div",{"aria-live":"polite"}), notice = h("div",{class:"ds-notice",role:"alert"});
  const check = button("校验并预览",inspect);
  const save = button("",submit,true);
  const form = h("fieldset",{class:"ds-form stack"},
    demo ? null : modes, where,
    h("div",{class:"ds-line"},field("数据集名称",name),field("题目格式",preset)),
    formatHint,subset,mapping,
    h("div",{class:"ds-bar"},h("strong",{},"样本预览 · 前 3 题"),check),pane);
  function reset() {
    checked = null;
    save.disabled = true;
    save.textContent = demo ? "保存预览" : reference ? "注册引用" : "确认导入";
    replace(notice);
    replace(pane,hint(reference?"只校验前 3 题。创建切片时会读取原文件。":"先校验文件，再核对题目和参考答案。"));
  }
  function applyFormat() {
    const raw = preset.value === fh;
    mapping.hidden = raw;
    subset.hidden = !raw;
    if (!raw) fields.forEach((f,i)=>f.value="$."+presets[preset.value][i]);
    replace(formatHint,raw?"选主文件 arcs.jsonl。无答案的行为题会跳过，关键词只用于近似问答评分。":
      preset.value.includes("按题展开")?"需预先展开为每条一题，对话为数组，题号不能重复。":
      preset.value === "标准格式"?"每条一题，包含题号、历史对话、问题、参考答案和类别。":
      "读取 question_id、haystack_sessions、question、answer 和 question_type。");
    reset();
  }
  function choose(ref) {
    reference = ref;
    preset.options[0].hidden = preset.options[0].disabled = ref || demo;
    if ((ref || demo) && preset.value===fh) preset.value="标准格式";
    replace(modes,...["导入副本","引用路径"].map((label,i)=>button(
      [icon(i?"folder":"upload",{size:16}),label],()=>choose(!!i),false,{"aria-pressed":String(ref===!!i)})));
    replace(where,ref ? field("本地文件路径",source,"填控制台项目内的相对路径，或允许目录内的绝对路径。原文件需保留。"):
      h("div",{class:"stack"},fileBox,h("div",{class:"ds-bar"},hint(demo?"只预览前三题。":"本机保存标准化题目，自动创建全量切片。请先脱敏。"),template())));
    applyFormat();
  }
  picker.onchange = async () => {
    reset();
    const file = picker.files[0];
    fileLabel.textContent = file ? file.name+" · "+(file.size/1048576).toFixed(2)+" MiB" : "选择 JSON 或 JSONL 文件";
    if (!file) return;
    if (!name.value || name.value===autoName) name.value = autoName = file.name.replace(/\.jsonl?$/i,"");
    const prefix = (await file.slice(0,65536).text()).trimStart();
    if (file !== picker.files[0] || reference) return;
    preset.value = !demo && (file.name.toLowerCase()==="arcs.jsonl" || (prefix.includes('"turns"') && prefix.includes('"probes"'))) ? fh :
      prefix.includes('"haystack_sessions"') ? "LongMemEval" : prefix.includes('"sample_id"') ? "LoCoMo（按题展开）" :
      prefix.includes('"history"') && !prefix.includes('"case_id"') ? "BEAM（按题展开）" : "标准格式";
    if (preset.value===fh) part.value = prefix.includes('"split"') ? "dev" : "all";
    applyFormat();
  };
  function lock(value) {
    busy = form.disabled = value;
    save.disabled = value || !checked || !allowed;
  }
  function showError(e) {
    const msg = (!e.status || e.status===400) && /[\u4e00-\u9fff]/.test(e.message) ? e.message :
      e.status===404?"控制台接口尚未更新，请重启控制台。":null;
    replace(notice,msg?h("div",{class:"alert alert-bad"},msg):failure(e));
  }
  async function inspect() {
    if (busy) return;
    reset(); lock(true);
    check.textContent="校验中…";
    try {
      const data = preset.value===fh ? {format:"fh",part:part.value} :
        {field_mapping:Object.fromEntries(keys.map((k,i)=>[k,fields[i].value.trim()]))};
      if (reference) {
        if (!source.value.trim()) throw Error("请填写路径。");
        data.source_path=source.value.trim();
      } else {
        const file=picker.files[0];
        if (!file || !/\.jsonl?$/i.test(file.name)) throw Error("请选择 JSON 或 JSONL 文件。");
        if (file.size>32*1048576) throw Error("文件超过 32 MiB，请拆分或引用路径。");
        data.filename=file.name;
        try { data.content=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer()); }
        catch { throw Error("文件无法读取，请检查 UTF-8 编码。"); }
      }
      const result=demo?localPreview(data):await c.checkDataset(data);
      replace(pane,summary(result));
      checked={data,result};
      if (!reference && !demo) save.textContent="导入 "+result.total_cases+" 题";
      pane.scrollIntoView?.({block:"nearest"});
    } catch(e) { showError(e); }
    finally {check.textContent="校验并预览";lock(false);}
  }
  async function submit() {
    if (!checked || !allowed || busy || !name.reportValidity()) return;
    if (!name.value.trim()) return showError(Error("请填写名称。"));
    lock(true);
    replace(notice,"正在保存…");
    try {
      const {data,result}=checked;
      data.name=name.value.trim();
      let saved;
      if (demo) {
        saved={id:"local-"+Date.now(),name:data.name,source_path:data.filename,field_mapping:data.field_mapping,
          total_cases:result.items.length,splits:[],samples:result.items};
        const state=readDemoState();
        state.datasets.unshift(saved);
        writeDemoState(state);
      } else saved=reference?await c.register(data):await c.importDataset(data);
      closeDrawer();
      ctx.navigate(target(ctx,"/datasets/"+encodeURIComponent(saved.id)));
    } catch(e) { showError(e);lock(false); }
  }
  choose(reference);
  openDrawer({width:680,title:h("div",{class:"row-tight"},demo?"预览数据集":"导入数据集",helpButton()),
    subtitle:demo?"交互预览仅保存前三条。退出预览后可真实导入。":allowed?"选择数据来源，核对题目后保存。":"当前只读，可校验。保存需启动时启用 --allow-writes。",
    body:form,footer:close=>[notice,button("取消",close),save]});
}
