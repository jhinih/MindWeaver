<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { Edge, LayoutNode } from '../types'

const props = defineProps<{
  nodes: LayoutNode[]
  edges: Edge[]
  selectedId: string | null
  collapsed: Set<string>
  resetKey: string
}>()

const emit = defineEmits<{
  (e: 'select', id: string): void
  (e: 'toggle', id: string): void
  (e: 'move', payload: { id: string; x: number; y: number }): void
  (e: 'refs', id: string): void
}>()

const palette = [
  ['#e0f2fe', '#0284c7'], ['#dcfce7', '#16a34a'], ['#fef3c7', '#d97706'],
  ['#ede9fe', '#7c3aed'], ['#ffe4e6', '#e11d48'], ['#ccfbf1', '#0d9488'],
]
const svgRef = ref<SVGSVGElement | null>(null)
const byId = computed(() => new Map(props.nodes.map(n => [n.id, n])))
const parents = computed(() => new Set(props.edges.map(e => e.from)))

const visible = computed(() => props.nodes.filter(n => {
  let p: string | null = n.parent
  while (p) {
    if (props.collapsed.has(p)) return false
    p = byId.value.get(p)?.parent ?? null
  }
  return true
}))
const visibleIds = computed(() => new Set(visible.value.map(n => n.id)))

/** 内容包围盒（含留白），仅用于「适应全图」与小地图，不参与视口变换。 */
const box = computed(() => {
  const ns = visible.value
  if (!ns.length) return { x: 0, y: 0, w: 800, h: 500 }
  const x = Math.min(...ns.map(n => n.x)) - 80
  const y = Math.min(...ns.map(n => n.y)) - 80
  const w = Math.max(...ns.map(n => n.x + n.width)) - x + 80
  const h = Math.max(...ns.map(n => n.y + n.height)) - y + 80
  return { x, y, w, h }
})

// ---- 视口变换：zoom = 屏幕像素 / 世界单位，center = 视口中心的世界坐标 ----
const MIN_ZOOM = 0.015
const MAX_ZOOM = 6
const viewport = ref({ w: 900, h: 600 })
const zoom = ref(1)
const center = ref({ x: 0, y: 0 })
const panning = ref(false)
const drag = ref<{ id: string; ox: number; oy: number; x0: number; y0: number } | null>(null)
const pan = ref<{ ox: number; oy: number; cx: number; cy: number } | null>(null)

const viewW = computed(() => viewport.value.w / zoom.value)
const viewH = computed(() => viewport.value.h / zoom.value)
const viewBox = computed(() =>
  `${center.value.x - viewW.value / 2} ${center.value.y - viewH.value / 2} ${viewW.value} ${viewH.value}`)
const zoomText = computed(() => `${Math.round(zoom.value * 100)}%`)

function measure() {
  const el = svgRef.value
  if (!el) return
  const r = el.getBoundingClientRect()
  viewport.value = { w: Math.max(r.width, 1), h: Math.max(r.height, 1) }
}
function worldAt(clientX: number, clientY: number) {
  const r = svgRef.value!.getBoundingClientRect()
  return {
    x: center.value.x - viewW.value / 2 + (clientX - r.left) / r.width * viewW.value,
    y: center.value.y - viewH.value / 2 + (clientY - r.top) / r.height * viewH.value,
  }
}
function setZoom(nz: number, ax?: number, ay?: number) {
  const z = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, nz))
  const anchor = ax !== undefined && ay !== undefined ? worldAt(ax, ay) : { ...center.value }
  let rx = 0.5, ry = 0.5
  if (ax !== undefined && ay !== undefined && svgRef.value) {
    const r = svgRef.value.getBoundingClientRect()
    rx = (ax - r.left) / r.width
    ry = (ay - r.top) / r.height
  }
  zoom.value = z
  center.value = {
    x: anchor.x + (0.5 - rx) * (viewport.value.w / z),
    y: anchor.y + (0.5 - ry) * (viewport.value.h / z),
  }
}
function fitView() {
  measure()
  const b = box.value
  setZoom(Math.min(viewport.value.w / b.w, viewport.value.h / b.h))
  center.value = { x: b.x + b.w / 2, y: b.y + b.h / 2 }
}
function focusRoot() {
  measure()
  const root = visible.value.find(n => !n.parent) ?? visible.value[0]
  zoom.value = 1
  center.value = root
    ? { x: root.x + root.width / 2, y: root.y + root.height / 2 + viewport.value.h * 0.12 }
    : { x: box.value.x + box.value.w / 2, y: box.value.y + box.value.h / 2 }
}
function stepZoom(f: number) { setZoom(zoom.value * f) }

// ---- 交互 ----
/** 拖拽开始时掐断浏览器原生的文本选择：
 *  preventDefault 抑制 pointerdown 派生的兼容性 mousedown，从源头不启动选区；
 *  body 挂 class 让拖出画布后途经的侧栏文字同样不可选；
 *  removeAllRanges 清掉按下前已经存在的蓝色高亮。 */
function beginDrag(e: PointerEvent) {
  e.preventDefault()
  document.body.classList.add('mw-no-select')
  window.getSelection()?.removeAllRanges()
}
function endDrag() { document.body.classList.remove('mw-no-select') }
function onWheel(e: WheelEvent) {
  setZoom(zoom.value * (e.deltaY < 0 ? 1.18 : 1 / 1.18), e.clientX, e.clientY)
}
function onCanvasDown(e: PointerEvent) {
  if (e.pointerType === 'mouse' && e.button !== 0) return
  beginDrag(e)
  pan.value = { ox: e.clientX, oy: e.clientY, cx: center.value.x, cy: center.value.y }
  panning.value = true
  svgRef.value?.setPointerCapture?.(e.pointerId)
}
function onDown(e: PointerEvent, n: LayoutNode) {
  beginDrag(e)
  drag.value = { id: n.id, ox: e.clientX, oy: e.clientY, x0: n.x, y0: n.y }
  ;(e.currentTarget as Element).setPointerCapture?.(e.pointerId)
  emit('select', n.id)
}
function onMove(e: PointerEvent) {
  const r = svgRef.value?.getBoundingClientRect()
  if (!r) return
  if (pan.value) {
    center.value = {
      x: pan.value.cx - (e.clientX - pan.value.ox) / r.width * viewW.value,
      y: pan.value.cy - (e.clientY - pan.value.oy) / r.height * viewH.value,
    }
    return
  }
  if (!drag.value) return
  const scale = r.width / viewW.value || 1
  emit('move', {
    id: drag.value.id,
    x: drag.value.x0 + (e.clientX - drag.value.ox) / scale,
    y: drag.value.y0 + (e.clientY - drag.value.oy) / scale,
  })
}
function onUp() { drag.value = null; pan.value = null; panning.value = false; endDrag() }
function onMiniUp() { miniDown.value = false; endDrag() }

/** 三种图型均为分层树：统一从父节点底边到子节点顶边，避免连线绕行横穿画布。 */
function edgePath(e: Edge): string {
  const a = byId.value.get(e.from), b = byId.value.get(e.to)
  if (!a || !b) return ''
  const ax = a.x + a.width / 2, bx = b.x + b.width / 2
  const dy = (b.y + b.height / 2) - (a.y + a.height / 2)
  const y1 = dy >= 0 ? a.y + a.height : a.y
  const y2 = dy >= 0 ? b.y : b.y + b.height
  const my = (y1 + y2) / 2
  return `M ${ax} ${y1} C ${ax} ${my}, ${bx} ${my}, ${bx} ${y2}`
}
/** 放大后可显示更完整标签，避免始终被截断成 12 字。 */
function label(s: string): string {
  const cap = zoom.value >= 1.6 ? 40 : zoom.value >= 0.8 ? 20 : 12
  return s.length > cap ? s.slice(0, cap - 1) + '…' : s
}
function colors(level: number): string[] { return palette[Math.min(level, palette.length - 1)] }

// ---- 小地图：超宽画布的全局导航 ----
const MINI_W = 220, MINI_H = 92
const miniX = (x: number) => (x - box.value.x) / box.value.w * MINI_W
const miniY = (y: number) => (y - box.value.y) / box.value.h * MINI_H
const miniNodeW = (w: number) => Math.max(1, w / box.value.w * MINI_W)
const miniNodeH = (h: number) => Math.max(1.5, h / box.value.h * MINI_H)
const miniView = computed(() => ({
  x: (center.value.x - viewW.value / 2 - box.value.x) / box.value.w * MINI_W,
  y: (center.value.y - viewH.value / 2 - box.value.y) / box.value.h * MINI_H,
  w: viewW.value / box.value.w * MINI_W,
  h: viewH.value / box.value.h * MINI_H,
}))
const miniDown = ref(false)
function onMini(e: PointerEvent) {
  beginDrag(e)
  const r = (e.currentTarget as Element).getBoundingClientRect()
  center.value = {
    x: box.value.x + (e.clientX - r.left) / r.width * box.value.w,
    y: box.value.y + (e.clientY - r.top) / r.height * box.value.h,
  }
  // 从「适应全图」的极小比例点进来时，顺手恢复到可读比例
  if (zoom.value < 0.6) setZoom(1)
  miniDown.value = true
  ;(e.currentTarget as Element).setPointerCapture?.(e.pointerId)
}
function onMiniMove(e: PointerEvent) { if (miniDown.value) onMini(e) }

let ro: ResizeObserver | null = null
onMounted(() => {
  measure()
  if (typeof ResizeObserver !== 'undefined' && svgRef.value) {
    ro = new ResizeObserver(() => measure())
    ro.observe(svgRef.value)
  }
  nextTick(focusRoot)
  // 指针捕获偶尔失效时，window 级松手仍能结束拖拽与禁选状态
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
})
onBeforeUnmount(() => {
  ro?.disconnect(); endDrag()
  window.removeEventListener('pointerup', onUp)
  window.removeEventListener('pointercancel', onUp)
})
watch(() => props.resetKey, () => nextTick(focusRoot))
</script>

<template>
  <div class="canvas-wrap">
    <svg ref="svgRef" class="canvas" :class="{ panning }" :viewBox="viewBox"
         @wheel.prevent="onWheel" @pointerdown="onCanvasDown"
         @pointermove="onMove" @pointerup="onUp" @pointercancel="onUp"
         @selectstart.prevent @dragstart.prevent>
      <defs>
        <pattern id="mw-grid" :width="40 / zoom" :height="40 / zoom"
                 :x="center.x - viewW / 2" :y="center.y - viewH / 2" patternUnits="userSpaceOnUse">
          <circle :cx="0.6 / zoom" :cy="0.6 / zoom" :r="1.1 / zoom" fill="#cbd5e1" />
        </pattern>
      </defs>
      <rect :x="center.x - viewW * 2" :y="center.y - viewH * 2"
            :width="viewW * 4" :height="viewH * 4" fill="#f8fafc" />
      <rect :x="center.x - viewW * 2" :y="center.y - viewH * 2"
            :width="viewW * 4" :height="viewH * 4" fill="url(#mw-grid)" />
      <template v-for="e in edges" :key="e.from + e.to">
        <path v-if="visibleIds.has(e.from) && visibleIds.has(e.to)"
              :d="edgePath(e)" fill="none" stroke="#94a3b8" :stroke-width="1.6 / zoom" />
      </template>
      <g v-for="n in visible" :key="n.id" class="node"
         @pointerdown.stop.prevent="onDown($event, n)">
        <title>{{ n.label }}</title>
        <rect :x="n.x" :y="n.y" :width="n.width" :height="n.height" rx="9"
              :fill="colors(n.level)[0]" :stroke="selectedId === n.id ? '#0f172a' : colors(n.level)[1]"
              :stroke-width="(selectedId === n.id ? 3 : 1.5) / zoom" />
        <text :x="n.x + n.width / 2" :y="n.y + n.height / 2 + 4"
              text-anchor="middle" font-size="12" fill="#0f172a">{{ label(n.label) }}</text>
        <g v-if="n.ref_count" @pointerdown.stop.prevent @click.stop="emit('refs', n.id)">
          <title>参考链接 {{ n.ref_count }} 条，点击查看</title>
          <circle :cx="n.x + n.width - 3" :cy="n.y + 2" r="9" fill="#0d9488" stroke="#fff" stroke-width="1.5" />
          <text :x="n.x + n.width - 3" :y="n.y + 5.5" text-anchor="middle" font-size="9"
                fill="#fff" pointer-events="none">{{ n.ref_count }}</text>
        </g>
        <g v-if="n.knowledge_count" @pointerdown.stop.prevent @click.stop="emit('refs', n.id)">
          <title>关联 AI 知识点 {{ n.knowledge_count }} 个</title>
          <circle :cx="n.x + 3" :cy="n.y + 2" r="5" fill="#7c3aed" />
        </g>
        <circle v-if="parents.has(n.id)" :cx="n.x + n.width + 8" :cy="n.y + n.height / 2"
                r="7" fill="#fff" :stroke="colors(n.level)[1]" stroke-width="1.5"
                @pointerdown.stop.prevent @click.stop="emit('toggle', n.id)" />
        <text v-if="parents.has(n.id)" :x="n.x + n.width + 8" :y="n.y + n.height / 2 + 3"
              text-anchor="middle" font-size="9" fill="#334155" pointer-events="none">
          {{ collapsed.has(n.id) ? '+' : '−' }}
        </text>
      </g>
    </svg>

    <div class="zoom-bar">
      <button title="缩小" @click="stepZoom(1 / 1.3)">−</button>
      <span class="z">{{ zoomText }}</span>
      <button title="放大" @click="stepZoom(1.3)">＋</button>
      <span class="sep"></span>
      <button title="1:1 原始大小，聚焦根节点" @click="focusRoot">1:1</button>
      <button title="适应全图" @click="fitView">适应全图</button>
      <span class="tip">滚轮缩放 · 拖拽空白平移 · 点小地图定位并放大</span>
    </div>

    <div class="mini-wrap">
      <div class="mini-title">全图导航（点击定位）</div>
      <svg class="mini" :viewBox="`0 0 ${MINI_W} ${MINI_H}`"
           @pointerdown="onMini" @pointermove="onMiniMove"
           @pointerup="onMiniUp" @pointercancel="onMiniUp"
           @selectstart.prevent @dragstart.prevent>
        <rect :x="0" :y="0" :width="MINI_W" :height="MINI_H" fill="#f8fafc" />
        <rect v-for="n in visible" :key="n.id"
              :x="miniX(n.x)" :y="miniY(n.y)" :width="miniNodeW(n.width)" :height="miniNodeH(n.height)"
              :fill="colors(n.level)[1]" opacity="0.65" />
        <rect :x="miniView.x" :y="miniView.y" :width="Math.max(miniView.w, 2)"
              :height="Math.max(miniView.h, 2)" fill="rgba(13,148,136,.14)"
              stroke="#0d9488" stroke-width="1.5" />
      </svg>
    </div>
  </div>
</template>

<style scoped>
.canvas-wrap { flex: 1; min-height: 0; position: relative; overflow: hidden;
  user-select: none; -webkit-user-select: none; }
.zoom-bar { position: absolute; left: 12px; top: 12px; z-index: 3; display: flex; align-items: center;
  gap: 6px; padding: 6px 8px; background: rgba(255,255,255,.94); border: 1px solid #e2e8f0;
  border-radius: 8px; box-shadow: 0 2px 10px rgba(15,23,42,.08); }
.zoom-bar button { padding: 4px 9px; font-size: 12px; }
.zoom-bar .z { min-width: 44px; text-align: center; font-size: 12px; font-weight: 600; color: #0d9488; }
.zoom-bar .sep { width: 1px; height: 18px; background: #e2e8f0; margin: 0 2px; }
.zoom-bar .tip { font-size: 11px; color: #94a3b8; margin-left: 4px; }
.mini-wrap { position: absolute; right: 12px; bottom: 12px; z-index: 3; width: 232px;
  background: rgba(255,255,255,.94); border: 1px solid #e2e8f0; border-radius: 8px;
  padding: 6px; box-shadow: 0 2px 10px rgba(15,23,42,.08); }
.mini-title { font-size: 10px; color: #64748b; margin-bottom: 4px; }
.mini { width: 220px; height: 92px; display: block; cursor: crosshair; touch-action: none; }
</style>
