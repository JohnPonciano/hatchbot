function csvField(value: string) {
  // Impede que conteúdo gerado seja interpretado como fórmula na planilha.
  const formula = /^[\s\p{Cf}]*[=+@\-＝＋＠－]/u.test(value) && !/^-\d+([.,]\d+)?$/.test(value)
  return '"' + (formula ? "'" : '') + value.replaceAll('"', '""') + '"'
}

export function tableCsv(rows: string[][]) {
  return '\uFEFF' + rows.map(row => row.map(csvField).join(';')).join('\r\n')
}
