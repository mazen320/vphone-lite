import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const html = readFileSync(new URL("webgame.html", import.meta.url), "utf8");
const source = html.match(/<script>([\s\S]*?)<\/script>/)[1];

function harness(supported = true) {
  const events = [], listeners = {}, button = {hidden:true}, panel = {}, status = {};
  const listen = (name, callback) => { listeners[name] = callback; };
  const game = {addEventListener:listen, focus() {}, width:400, height:800};
  const gl = {getParameter:() => 1024, getExtension:() => null};
  const document = {
    getElementById:id => ({"unity-canvas":game, status, play:button, screen:panel})[id],
    createElement:() => ({getContext:() => supported ? gl : null}),
    addEventListener:listen, head:{appendChild:script => script.onload()}, hidden:false
  };
  let next, time = 0;
  runInNewContext(source, {
    document, performance:{now:() => time},
    fetch: async (url, data) => {
      assert.equal(url, "/event");
      events.push(JSON.parse(data.body));
    },
    requestAnimationFrame:fn => { next = fn; },
    createUnityInstance:async (canvas, config, progress) => {
      assert.equal(canvas, game);
      progress(.9);
      config.preRun[0]();
      progress(1);
    }
  });
  return {
    events, button, panel, listeners,
    frame(t) { time = t; next(); },
    visibility(hidden) { document.hidden = hidden; listeners.visibilitychange(); }
  };
}

test("waits for a gesture and reports startup stages", async () => {
  const h = harness();
  assert.deepEqual(h.events, [["webgl2", 0, 1024]]);
  assert.equal(h.button.hidden, false);
  await h.button.onclick();
  assert.equal(h.panel.hidden, true);
  assert.deepEqual(h.events.slice(1), [
    ["start",0], ["progress",0,90], ["runtime",0], ["progress",0,100], ["ready",0,400,800]
  ]);
});

test("retains stalls and resets partial intervals when hidden", async () => {
  const h = harness();
  await h.button.onclick();
  h.frame(0);
  h.frame(20);
  h.visibility(true);
  h.frame(20000);
  h.visibility(false);
  h.frame(25000);
  h.listeners.pointerdown();
  h.frame(25025);
  h.frame(25075);
  h.frame(35000);
  h.frame(45000);
  assert.deepEqual(h.events.slice(-3), [
    ["pointer",25025,25],
    ["window",35000,10000,3,50,9925,9925,2],
    ["window",45000,10000,1,10000,10000,10000,1]
  ]);
});

test("stops after context loss and handles devices without WebGL 2", async () => {
  const unavailable = harness(false);
  assert.deepEqual(unavailable.events, [["no-webgl2",0]]);
  assert.equal(unavailable.button.hidden, true);
  const h = harness();
  await h.button.onclick();
  h.frame(0);
  h.listeners.webglcontextlost();
  h.frame(15000);
  assert.equal(h.panel.hidden, false);
  assert.deepEqual(h.events.at(-1), ["lost",0]);
});
