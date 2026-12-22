function csvField(value: string) {
  // Impede que conteúdo gerado seja interpretado como fórmula na planilha.
  const formula = /^[\s\p{Cf}]*[=+@\-＝＋＠－]/u.test(value) && !/^-\d+([.,]\d+)?$/.test(value)
  return '"' + (formula ? "'" : '') + value.replaceAll('"', '""') + '"'
}

export function tableCsv(rows: string[][]) {
  return '\uFEFF' + rows.map(row => row.map(csvField).join(';')).join('\r\n')
}

/** Lê CSV com vírgula, ponto e vírgula ou tab, com campos entre aspas. */
export function readCsv(text: string, limit = Infinity): string[][] {
  const source = text.replace(/^\uFEFF/, '')
  const head = source.slice(0, source.search(/\r?\n|$/)).replace(/"[^"]*"/g, '')
  const separator = [';', '\t', ','].reduce((best, item) => head.split(item).length > head.split(best).length ? item : best, ',')
  const rows: string[][] = []
  let row: string[] = []
  let field = ''
  let quoted = false
  for (let index = 0; index < source.length && rows.length < limit; index++) {
    const char = source[index]
    if (quoted) {
      if (char !== '"') field += char
      else if (source[index + 1] === '"') { field += '"'; index++ }
      else quoted = false
    } else if (char === '"' && !field) quoted = true
    else if (char === separator) { row.push(field); field = '' }
    else if (char === '\n') { rows.push([...row, field.replace(/\r$/, '')]); row = []; field = '' }
    else field += char
  }
  if ((field || row.length) && rows.length < limit) rows.push([...row, field])
  return rows
}
