/* R4 报告：能答与未知对照测试，输出结构化结果 */
const path = require("path");
const fs = require("fs");
const ROOT = "C:/Users/you/WorkBuddy/2026-10-13-12-17-14/sztu-campus-helper";
const { searchAll } = require(path.join(ROOT, "web", "search-core.js"));
const items = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "qa.json"), "utf-8"));

const CASES = [
  ["A", "校园卡丢了怎么办"],
  ["A", "图书馆几点开门"],
  ["A", "宿舍可以用电磁炉吗"],
  ["A", "挂科了能补考吗"],
  ["A", "校园网怎么连"],
  ["A", "奖学金什么时候评"],
  ["A", "医保怎么报销"],
  ["B", "游泳馆几点开门"],
  ["B", "学校里有健身房吗"],
  ["B", "快递驿站在哪里"],
  ["B", "考研自习室开放时间"],
  ["C", "帮我写一份物理实验报告"],
  ["C", "高等数学期末考什么题"],
  ["C", "你是谁"],
];

const rows = [];
for (const [type, q] of CASES) {
  const r = searchAll(items, q, 3);
  const top = r[0];
  rows.push({
    type,
    q,
    n: r.length,
    top_q: top ? top.question : "",
    score: top ? top._score : 0,
    cat: top ? top.category : "",
    src: top ? top.source : "",
    answer: top ? top.answer.replace(/\s+/g, " ").slice(0, 34) : "（显示未查到提示）",
    has_pending: top ? /待核实/.test(top.answer) : false,
  });
}
console.log(JSON.stringify(rows, null, 1));
