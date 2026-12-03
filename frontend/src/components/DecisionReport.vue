<script setup>
import { computed, ref, onMounted, onBeforeUnmount, watch, nextTick } from "vue";
import MarkdownIt from "markdown-it";
import DOMPurify from "dompurify";
import { safeUrl } from "../api";
const props = defineProps({
  report: String,
  chat: Boolean,
  citations: { type: Array, default: () => [] },
});
const preview = ref(null), overflow = ref(false);
function measure() { overflow.value = !!preview.value && preview.value.scrollHeight > preview.value.clientHeight + 2; }
onMounted(() => nextTick(measure));
watch(() => props.report, () => nextTick(measure));
let observer;
onBeforeUnmount(() => observer?.disconnect());
onMounted(() => { observer = new ResizeObserver(measure); if (preview.value) observer.observe(preview.value); });
const selected = ref(null),
  opened = ref(false);
const md = new MarkdownIt({ html: false, linkify: false, breaks: true });
md.validateLink = (url) => !!safeUrl(url);
md.renderer.rules.image = (tokens, index) =>
  md.utils.escapeHtml(tokens[index].content || "");
md.renderer.rules.text = (tokens, index) =>
  md.utils
    .escapeHtml(tokens[index].content)
    .replace(/\[(\d+(?:\s*[,，、]\s*\d+)*)\]/g, (_, group) =>
      group
        .match(/\d+/g)
        .map(
          (id) =>
            `<button type="button" class="citation-link" data-citation="${id}" aria-label="查看引用${id}">[${id}]</button>`,
        )
        .join(""),
    );
const rendered = computed(() =>
  DOMPurify.sanitize(md.render(props.report || ""), {
    FORBID_TAGS: ["img", "style", "iframe", "script"],
    ADD_ATTR: ["data-citation"],
  }),
);
function openCitation(id) {
  selected.value = props.citations.find((c) => String(c.id) === String(id)) || {
    id,
    unavailable: true,
  };
  opened.value = true;
}
function click(event) {
  const button = event.target.closest("[data-citation]");
  if (button) openCitation(button.dataset.citation);
}
</script>
<template>
  <section class="panel report-panel">
    <h2 v-if="!chat">决策结论与建议</h2>
    <div ref="preview" class="markdown-report" :class="{ 'report-preview': !chat }" @click="click" v-html="rendered"></div>
    <p v-if="overflow && !chat" class="muted small">报告较长，下方可展开完整报告。</p>
    <div v-if="citations.length" class="report-sources">
      <h3>本任务知识来源</h3>
      <button
        v-for="c in citations"
        :key="c.id"
        class="source-item"
        @click="openCitation(c.id)"
      >
        <span>{{ c.label }}</span
        >{{ c.title
        }}<small>{{ c.source_id }} · {{ c.location || "未提供定位" }}</small>
      </button>
    </div>
    <details v-if="overflow && !chat" class="full-report">
      <summary>展开完整决策报告</summary>
      <div class="markdown-report" @click="click" v-html="rendered"></div>
    </details>
  </section>
  <el-dialog v-model="opened" title="知识引用详情" width="780px">
    <template v-if="selected"
      ><el-alert
        v-if="selected.unavailable"
        type="warning"
        :closable="false"
        :title="`来源不可用：本任务未保存引用[${selected.id}]，不会生成或替换来源。`"
      />
      <template v-else
        ><h2>{{ selected.label }} {{ selected.title }}</h2>
        <p class="muted">
          资料编号：{{
            selected.source_id ||
            selected.standard_id ||
            selected.document_id ||
            "未提供"
          }}
          · 定位：{{ selected.location || "未提供" }}
        </p>
        <p>{{ selected.source_note || "未注明资料性质" }}</p>
        <pre class="snippet citation-content">{{ selected.content }}</pre>
        <a
          v-if="safeUrl(selected.source_url)"
          :href="safeUrl(selected.source_url)"
          target="_blank"
          rel="noopener noreferrer"
          >原始来源：{{ selected.source_url }}</a
        >
        <p class="table-note">
          此内容来自当前任务保存的引用，查看历史不会重新检索。
        </p></template
      >
    </template>
  </el-dialog>
</template>
