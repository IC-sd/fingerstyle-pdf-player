<script setup lang="ts">
defineProps<{ numbers: number[]; reasons: Record<number, string>; current?: number }>();
defineEmits<{ inspect: [number: number] }>();
</script>

<template>
  <section class="rhythm-review" aria-label="估计节奏提示">
    <p>{{ numbers.length }} 个小节将使用估计节奏，点击小节号查看原谱。</p>
    <div class="review-grid">
      <button v-for="n in numbers" :key="n" type="button" :aria-label="`核对第 ${n} 小节`"
        :title="reasons[n]" :aria-description="reasons[n]" :aria-current="current === n ? 'true' : undefined" @click="$emit('inspect', n)">{{ n }}</button>
    </div>
  </section>
</template>

<style scoped>
.rhythm-review { margin: 10px 0 14px; font-size: 12px; }
.rhythm-review p { color: #805d28; line-height: 1.7; margin: 0 0 8px; }
.review-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(34px, 1fr)); gap: 5px; max-height: 128px; overflow-y: auto; padding: 2px; }
.review-grid button { background: #f6efdf; color: #775522; border: 1px solid #e8d6b6; border-radius: 5px; height: 27px; font-variant-numeric: tabular-nums; }
.review-grid button:hover, .review-grid button[aria-current] { background: #87632f; color: #fff; }
</style>
