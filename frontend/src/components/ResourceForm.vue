<script setup>
import { farmTables } from "../fields";
defineProps({
  fields: Array,
  values: Object,
  references: { type: Object, default: () => ({}) },
  lockedKey: String,
});
</script>
<template>
  <el-form label-position="top" class="form-grid" @submit.prevent>
    <el-form-item
      v-for="f in fields"
      :key="f.key"
      :label="f.label"
      :required="!f.optional && f.type !== 'boolean'"
      :class="{ wide: f.type === 'textarea' }"
    >
      <el-input-number
        v-if="f.type === 'number'"
        v-model="values[f.key]"
        :aria-label="f.label"
        :controls="false"
        :disabled="f.key === lockedKey"
      />
      <el-date-picker
        v-else-if="['date', 'datetime'].includes(f.type)"
        v-model="values[f.key]"
        :aria-label="f.label"
        :type="f.type"
        :value-format="f.type === 'date' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss'"
        :placeholder="f.type === 'date' ? '选择日期' : '选择采样时间'"
      />
      <el-switch
        v-else-if="f.type === 'boolean'"
        v-model="values[f.key]"
        :aria-label="f.label"
      />
      <el-select
        v-else-if="f.type === 'reference'"
        v-model="values[f.key]"
        :aria-label="f.label"
        filterable
        placeholder="请选择关联对象"
      >
        <el-option
          v-for="row in references[f.table] || []"
          :key="row[farmTables[f.table].pk]"
          :value="row[farmTables[f.table].pk]"
          :label="`${row[farmTables[f.table].pk]} · ${row.name || row.breed}`"
        />
      </el-select>
      <el-select
        v-else-if="f.type === 'select'"
        v-model="values[f.key]"
        :aria-label="f.label"
        :multiple="f.multiple"
        :allow-create="f.custom"
        filterable
        :clearable="f.optional"
        default-first-option
        placeholder="请选择"
      >
        <el-option
          v-for="o in f.options"
          :key="o.value"
          :label="o.label"
          :value="o.value"
        />
      </el-select>
      <el-input
        v-else
        v-model="values[f.key]"
        :aria-label="f.label"
        :type="f.type === 'textarea' ? 'textarea' : 'text'"
        :rows="3"
        :disabled="f.key === lockedKey"
      />
    </el-form-item>
  </el-form>
</template>
