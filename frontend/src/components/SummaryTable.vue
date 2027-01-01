<script setup>
defineProps({
  birds: { type: Array, required: true },
  columns: { type: Array, required: true },
  totals: { type: Array, required: true },
})

const format = new Intl.NumberFormat('zh-CN').format
</script>

<template>
  <table aria-label="各物种入库记录数">
    <thead>
      <tr>
        <th scope="col">物种</th>
        <th v-for="column in columns" :key="column.key" scope="col">{{ column.title }}</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="bird in birds" :key="bird.scientific_name">
        <th scope="row">{{ bird.name_zh }}<em>{{ bird.scientific_name }}</em></th>
        <td v-for="column in columns" :key="column.key">{{ format(bird[column.key]) }}</td>
      </tr>
    </tbody>
    <tfoot v-if="birds.length">
      <tr>
        <th scope="row">合计</th>
        <td v-for="(column, index) in columns" :key="column.key">{{ format(totals[index]) }}</td>
      </tr>
    </tfoot>
  </table>
</template>
