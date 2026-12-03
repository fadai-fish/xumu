<script setup>
import { computed } from "vue";

// Original layered SVG drawn for this project; no remote or third-party artwork.
// Pure presentation: the parent owns the task and passes its actual state.
const props = defineProps({
  state: {
    type: String,
    default: "idle",
    validator: (value) => ["idle", "thinking", "waiting", "finished", "error", "listening", "recognizing", "synthesizing", "speaking"].includes(value),
  },
  compact: Boolean,
  avatar: Boolean,
  still: Boolean,
  statusText: { type: String, default: "" },
  mouthOpen: { type: Number, default: 0 },
});
const labels = {
  idle: "等待您的提问",
  synthesizing: "正在准备语音",
  speaking: "正在语音播报",
  listening: "正在聆听",
  recognizing: "正在识别语音",
  thinking: "正在分析养殖问题",
  waiting: "需要您补充信息",
  finished: "分析已完成",
  error: "任务或连接异常",
};
const opening = computed(() => Number.isFinite(props.mouthOpen)
  ? Math.max(0, Math.min(1, props.mouthOpen)) : 0);
</script>

<template>
  <section class="digital-human" :class="[state, { compact, avatar, still }]" :data-state="state" aria-label="禾安 · 养殖决策助手">
    <div class="human-stage">
      <svg class="human-art" :viewBox="avatar ? '108 26 145 180' : compact ? '96 28 168 220' : '0 0 360 440'" role="img" aria-label="身穿绿色工作马甲、手持记录夹的半身养殖顾问">
        <ellipse class="human-shadow" cx="180" cy="423" rx="127" ry="10" fill="#bed5c6" opacity=".5" />
        <g class="human-body">
          <!-- Shirt, waistcoat and arms; head is separately controllable. -->
          <path d="M117 214 Q84 216 72 248 L52 353 Q48 373 65 384 L91 394 L102 307 L101 424 H260 L257 307 L272 391 L299 380 Q313 372 308 353 L289 248 Q280 224 244 214Z" fill="#e9efe9" stroke="#c5d4cb" stroke-width="2" />
          <path d="M121 211 L149 205 H210 L241 212 L257 256 L258 423 H102 L105 254Z" fill="#397561" />
          <path d="M153 207 L180 228 L208 207 L216 237 L180 270 L145 236Z" fill="#fcfcf5" />
          <path d="M123 215 L147 208 L177 270 L168 423 H102 L105 259Z" fill="#44836c" />
          <path d="M208 208 L235 214 L254 260 L258 423 H184 L182 271Z" fill="#2b6553" />
          <path d="M123 215 L116 257 L137 254 L132 269 L167 310 M235 215 L244 256 L222 254 L229 270 L190 310" fill="none" stroke="#71a38b" stroke-width="2" />
          <path d="M177 272 L176 421" stroke="#d4dfd5" stroke-width="3" />
          <path d="M117 317 H154 V349 Q134 357 117 349Z" fill="#356c59" stroke="#75a08a" />
          <rect x="207" y="274" width="29" height="35" rx="4" fill="#f4f3e7" />
          <path d="M214 285 H230 M214 291 H227 M214 297 H224" stroke="#6a8c7b" stroke-width="2" />
          <path d="M209 270 L218 251 L230 270" fill="none" stroke="#9bb6a6" stroke-width="2" />
          <path d="M66 285 L58 351 Q52 372 74 381 L143 395 L155 374 L91 352 L97 296" fill="#eff2ec" stroke="#c5d4cb" stroke-width="2" />
          <path d="M287 289 L300 353 Q306 371 286 381 L249 391 L239 367 L270 352 L261 296" fill="#e2eae3" stroke="#c5d4cb" stroke-width="2" />
          <path d="M143 374 Q153 365 166 369 L180 375 Q186 381 181 388 L160 400 L142 394Z" fill="#e6b293" />
          <!-- Clipboard held in front of the torso. -->
          <g transform="rotate(-9 212 365)">
            <rect x="166" y="312" width="95" height="113" rx="7" fill="#284b40" />
            <rect x="173" y="322" width="81" height="94" rx="3" fill="#f4f0df" />
            <rect x="194" y="308" width="40" height="16" rx="4" fill="#a8bdb0" />
            <path d="M184 342 H239 M184 354 H232 M184 366 H239 M184 378 H221" stroke="#a4b5a4" stroke-width="3" stroke-linecap="round" />
            <path d="M184 395 L191 401 L204 388" fill="none" stroke="#4b8169" stroke-width="3" stroke-linecap="round" />
          </g>
          <path d="M259 367 Q249 360 240 364 L228 370 Q223 375 229 379 L244 377 L234 386 Q229 395 236 397 Q247 399 259 389 L270 380Z" fill="#e6b293" />
          <path d="M247 378 L239 385 M252 383 L244 390" stroke="#ca9278" stroke-width="1.5" stroke-linecap="round" />
          <g class="human-head">
            <path d="M155 175 H205 L208 211 Q180 236 152 211Z" fill="#e7b699" />
            <path d="M155 180 Q181 200 205 180 L204 195 Q180 213 155 195Z" fill="#d6a083" />
            <path d="M126 138 Q109 145 109 123 Q107 108 123 111 M235 139 Q252 144 252 123 Q252 109 238 111" fill="#e6b293" />
            <path d="M118 112 Q111 59 140 42 Q158 24 190 31 Q239 28 246 75 L239 130 L120 133Z" fill="#303d38" />
            <path d="M124 99 Q125 67 150 61 Q174 49 201 62 Q233 70 237 98 L232 148 Q224 181 181 195 Q139 182 128 152Z" fill="#efc4a6" />
            <path d="M124 111 Q117 99 120 78 Q122 41 165 38 Q205 22 232 54 Q247 72 236 115 L229 88 Q210 86 190 62 Q158 91 131 83Z" fill="#303d38" />
            <path d="M132 64 Q156 42 181 44 M194 43 Q216 48 226 65" fill="none" stroke="#4e5b50" stroke-width="4" stroke-linecap="round" />
            <path d="M139 111 Q151 105 164 110 M198 110 Q211 105 224 111" fill="none" stroke="#4a4c40" stroke-width="3.5" stroke-linecap="round" />
            <g class="human-eyes">
              <path d="M138 122 Q151 115 165 122 Q153 131 139 124 M197 122 Q210 115 224 122 Q212 131 198 124" fill="#fff8ed" />
              <ellipse cx="153" cy="122" rx="4.3" ry="5.3" fill="#35463d" />
              <ellipse cx="210" cy="122" rx="4.3" ry="5.3" fill="#35463d" />
              <circle cx="154" cy="120" r="1.4" fill="#fff" /><circle cx="211" cy="120" r="1.4" fill="#fff" />
              <path d="M138 122 Q151 115 165 122 M197 122 Q210 115 224 122" fill="none" stroke="#515348" stroke-width="2" stroke-linecap="round" />
            </g>
            <path d="M180 123 L175 143 Q180 147 187 142" fill="none" stroke="#cc997e" stroke-width="2" stroke-linecap="round" />
            <ellipse cx="143" cy="143" rx="9" ry="4" fill="#df9f8e" opacity=".28" />
            <ellipse cx="218" cy="143" rx="9" ry="4" fill="#df9f8e" opacity=".28" />
            <!-- Mouth opening is supplied from actual playback energy, never a loop animation. -->
            <g class="human-mouth">
              <path v-if="opening <= 0.02" d="M167 160 Q180 168 194 159" fill="none" stroke="#a36859" stroke-width="2.5" stroke-linecap="round" />
              <ellipse v-else cx="181" cy="162" :rx="12 - opening * 2" :ry="1 + opening * 8" fill="#774e44" stroke="#a36859" stroke-width="1.5" />
              <path d="M174 173 Q181 176 188 172" fill="none" stroke="#d8a386" stroke-width="1.5" stroke-linecap="round" />
            </g>
          </g>
        </g>
      </svg>
    </div>
    <div v-if="!avatar" class="human-caption">
      <span v-if="!compact" class="human-role">数字人 · 养殖决策助手</span>
      <h2>禾安<span v-if="compact"> · 养殖决策助手</span></h2>
      <p class="human-status" role="status" aria-live="polite" aria-atomic="true"><i aria-hidden="true"></i>{{ statusText || labels[state] }}</p>
    </div>
  </section>
</template>

<style scoped>
.digital-human { --human-accent: #397b5e; text-align: center; }
.human-stage { position: relative; width: 100%; max-width: 360px; margin: 0 auto; }
.human-stage::before { content: ""; position: absolute; inset: 12% 1% 3%; border-radius: 48% 48% 16px 16px; background: linear-gradient(155deg, #dceade, #f0f5ed); border: 1px solid #d2e2d3; }
.human-art { display: block; position: relative; width: 100%; height: auto; }
.human-body { transform-origin: 180px 423px; animation: human-breathe 6s ease-in-out infinite; }
.human-head { transform-origin: 180px 206px; transition: transform .65s ease; }
.human-eyes { transform-box: fill-box; transform-origin: center; animation: human-blink 6.7s ease-in-out infinite; }
.thinking .human-head { transform: rotate(-2deg); }
.waiting .human-head { transform: rotate(1.5deg); }
.thinking, .recognizing, .synthesizing { --human-accent: #517e94; }
.listening { --human-accent: #247d66; }
.listening .human-head { transform: rotate(1.5deg); }
.waiting { --human-accent: #a17a32; }
.error { --human-accent: #ad5d51; }
.human-caption { margin-top: 12px; }
.human-role { color: #6e8878; letter-spacing: 2px; font-size: 11px; }
.human-caption h2 { font-size: 25px; letter-spacing: 4px; margin: 7px 0 9px; }
.human-status { display: inline-flex; justify-content: center; align-items: center; gap: 7px; color: var(--human-accent); background: #ffffffc9; border: 1px solid #dce7df; border-radius: 20px; padding: 6px 13px; font-size: 12px; margin: 0; }
.human-status i { width: 6px; height: 6px; flex-shrink: 0; background: currentColor; border-radius: 50%; }
.compact { display: flex; align-items: center; gap: 10px; text-align: left; min-width: 0; }
.compact .human-stage { width: 84px; flex: 0 0 84px; margin: 0; }
.compact .human-stage::before { border-radius: 14px; inset: 0; }
.compact .human-caption { margin: 0; min-width: 0; }
.compact .human-caption h2 { font-size: 14px; letter-spacing: 0; margin: 0 0 6px; }
.compact .human-caption h2 span { font-size: 11px; font-weight: 400; color: #708779; }
.compact .human-status { font-size: 11px; padding: 3px 9px; }
.avatar { width: 44px; flex-shrink: 0; }
.avatar .human-stage { width: 44px; border-radius: 12px; overflow: hidden; background: #e3eee4; }
.avatar .human-stage::before { display: none; }
.still .human-body, .still .human-eyes { animation: none; }
.still .human-head { transform: none; transition: none; }
@keyframes human-breathe { 0%, 100% { transform: translateY(0) scaleY(1); } 50% { transform: translateY(-1px) scaleY(1.006); } }
@keyframes human-blink { 0%, 42%, 46%, 100% { transform: scaleY(1); } 44% { transform: scaleY(.06); } }
@media (prefers-reduced-motion: reduce) {
  .human-body, .human-eyes { animation: none; }
  .human-head { transition: none; }
}
</style>
