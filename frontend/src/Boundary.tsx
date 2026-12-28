import { Component } from 'react'
import type { ReactNode } from 'react'

/** Um erro ao desenhar fica só no pedaço que quebrou. Sem isso, o React apaga o app inteiro. */
class Boundary extends Component<{ children: ReactNode; name: string; fallback: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch(error: unknown) {
    console.error(`${this.props.name} não pôde ser exibida`)
    // Continua contando como erro da página: as jornadas falham e o navegador registra.
    reportError(error)
  }
  render() { return this.state.failed ? this.props.fallback : this.props.children }
}

export function MessageBoundary({ children }: { children: ReactNode }) {
  return <Boundary name="Mensagem" fallback={<div className="message-error">Esta mensagem não pôde ser exibida aqui.</div>}>{children}</Boundary>
}

/** Com `key` da página: trocar de página tenta de novo. */
export function PageBoundary({ children }: { children: ReactNode }) {
  return <Boundary name="Página" fallback={<section className="list-page"><div className="empty-state" role="alert">
    <h2>Esta tela não abriu</h2>
    <p>O resto do ZaiZai continua funcionando. Recarregue para tentar de novo.</p>
    <button className="secondary" onClick={() => window.location.reload()}>Recarregar</button>
  </div></section>}>{children}</Boundary>
}
