import type { BotColor, BotFocus, BotInput, BotShape, BotTone } from './api'

export const focuses: Record<BotFocus, { label: string; description: string; template: string }> = {
  research: {
    label: 'Pesquisa',
    description: 'Busca dados, confere formulários e traz o que encontrou.',
    template: 'Confira os formulários no CRM e compartilhe o resultado com a equipe.',
  },
  analysis: {
    label: 'Análise',
    description: 'Lê o que a equipe trouxe e resume o que importa.',
    template: 'Use a checagem da equipe para agrupar as pendências por origem.',
  },
  followup: {
    label: 'Acompanhamento',
    description: 'Fica de olho e propõe novas checagens quando você pedir.',
    template: 'Quando eu pedir, proponha uma nova checagem e aguarde minha confirmação.',
  },
}
export const focusOptions = Object.keys(focuses) as BotFocus[]

export const tones: Record<BotTone, { label: string; sample: string }> = {
  direct: { label: 'Direto', sample: 'Achei 2 pendências. Quer que eu agende?' },
  friendly: { label: 'Amigável', sample: 'Oi! Dei uma olhada e achei 2 pendências pra gente.' },
  formal: { label: 'Formal', sample: 'Identifiquei duas pendências. Posso agendar uma checagem?' },
  playful: { label: 'Divertido', sample: 'Missão cumprida! Achei 2 leads fugitivos.' },
}
export const toneOptions = Object.keys(tones) as BotTone[]

export const colors: Record<BotColor, { label: string; hex: string }> = {
  teal: { label: 'Turquesa', hex: '#4fb8a4' },
  violet: { label: 'Violeta', hex: '#8b5cf6' },
  pink: { label: 'Rosa', hex: '#ec4899' },
  sky: { label: 'Azul', hex: '#3b82f6' },
  moss: { label: 'Verde', hex: '#4ade80' },
  ember: { label: 'Laranja', hex: '#f97316' },
  gold: { label: 'Amarelo', hex: '#facc15' },
  pearl: { label: 'Pérola', hex: '#e7e5e4' },
}
export const colorOptions = Object.keys(colors) as BotColor[]

export const shapes: Record<BotShape, string> = {
  round: 'Bolinha', square: 'Quadrado', flower: 'Flor', star: 'Estrela', clover: 'Trevo', bean: 'Feijão',
}
export const shapeOptions = Object.keys(shapes) as BotShape[]

export const nameIdeas = ['Radar', 'Lupa', 'Vigia', 'Faísca', 'Bússola', 'Eco']

export const emptyProfile: BotInput = {
  name: '', focus: 'research', tone: 'friendly', color: 'teal', shape: 'round', instructions: focuses.research.template,
}
