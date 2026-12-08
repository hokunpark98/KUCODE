<template>
  <section class="matching">
    <h1>과목 저장소 매칭 진단</h1>
    <p>읽기 전용입니다. 새로고침해도 과목 연결이나 크롤링이 실행되지 않습니다.</p>
    <form @submit.prevent="load">
      <label>연도 <input v-model="year" inputmode="numeric" placeholder="최신 연도"></label>
      <label>학기 <select v-model="semester"><option value="">최신 학기</option><option value="1">1학기</option><option value="2">2학기</option></select></label>
      <button :disabled="loading">조회</button>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="loading">조회 중…</p>
    <template v-else-if="result">
      <p>학기는 인식되지만 해당 과목을 못 찾은 저장소: {{ result.unmatched }}개</p>
      <table v-if="result.courses.length">
        <thead><tr><th>학수번호</th><th>과목</th><th>기존 연결</th><th>기존 규칙 후보</th><th>보정으로 추가된 후보</th><th>충돌</th></tr></thead>
        <tbody><tr v-for="c in result.courses" :key="c.course_id">
          <td>{{ c.course_id }}</td><td>{{ c.name }}</td><td>{{ c.existing }}</td>
          <td>{{ c.legacy }}</td><td>{{ c.new }}</td><td>{{ c.conflicts }}</td>
        </tr></tbody>
      </table>
      <p v-else>해당 학기에 등록된 과목이 없습니다.</p>
    </template>
  </section>
</template>
<script setup>
import { onMounted, ref } from 'vue'
import { getCourseMatchingPreview } from '@/api.js'
const year = ref('')
const semester = ref('')
const result = ref(null)
const error = ref('')
const loading = ref(false)
async function load() {
  loading.value = true
  error.value = ''
  try {
    const { data } = await getCourseMatchingPreview({year: year.value, semester: semester.value})
    result.value = data
    if (data.year != null) year.value = String(data.year)
    if (data.semester != null) semester.value = String(data.semester)
  } catch (e) {
    error.value = e.response?.data?.message || '진단 결과를 불러오지 못했습니다.'
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>
<style scoped>
.matching { padding: 24px; overflow-x: auto; }
form { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
th, td { border-bottom: 1px solid #ddd; padding: 8px 12px; text-align: left; }
</style>
