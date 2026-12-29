import { Blocks, BellRing, Building2, House, InboxIcon, ListChecks, LockKeyhole, Plug, MessageCircle, Sparkles, Target, UsersRound, X } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { User } from './api'
import { Modal } from './Spaces'

export type NewsAction = 'spaces' | 'team' | 'card' | 'approvals' | 'today' | 'goals' | 'customers'
interface Item { icon: LucideIcon; title: string; text: string; action?: NewsAction; label?: string; adminOnly?: boolean }
interface Edition { id: string; date: string; items: Item[] }

/**
 * Novidades, da mais nova para a mais antiga. Lançou algo que a pessoa vai notar? Ponha uma edição
 * no topo com um id novo: a janela abre sozinha uma vez para cada pessoa. Escreva o que ela ganha.
 */
export const editions: Edition[] = [
  {
    id: '2026-12-clientes', date: 'Dezembro de 2026',
    items: [
      { icon: UsersRound, title: 'O bot lembra de chamar', text: 'Lembrar um pagamento, chamar quem sumiu ou pedir avaliação. Você aprova cada mensagem, e ele para quando o cliente responde.', action: 'customers', label: 'Abrir Clientes' },
      { icon: LockKeyhole, title: 'Memória de cada cliente', text: 'Peça para o bot anotar algo sobre um cliente. Você vê até quando fica guardado e apaga quando quiser.' },
    ],
  },
  {
    id: '2026-12-metas', date: 'Também em dezembro',
    items: [
      { icon: Target, title: 'Metas com número e prazo', text: 'Conte onde quer chegar. O bot propõe a meta, mostra se ela está no ritmo e sugere o próximo passo da semana.', action: 'goals', label: 'Abrir Metas' },
      { icon: BellRing, title: 'A equipe chama quando importa', text: 'Meta atrasada, cliente esperando ou pedido parado: no máximo um aviso por dia, com o motivo. Você escolhe os assuntos em Perfil.' },
      { icon: Sparkles, title: 'Memória que se corrige', text: 'Mudou um preço? O fato novo entra no lugar do antigo. E dá para trazer, em Perfil, o que outra IA já sabe sobre você.' },
    ],
  },
  {
    id: '2026-12-cofre', date: 'Também em dezembro',
    items: [
      { icon: ListChecks, title: 'O bot diz o que precisa', text: 'Ao nascer, ele pede na conversa o que falta para trabalhar, como o WhatsApp, a agenda ou os preços. É só tocar.' },
      { icon: LockKeyhole, title: 'Senha fora da conversa', text: 'Quando um site pede login, aparece um cartão seguro. A senha fica criptografada, e só aquele bot a usa, só naquele site.' },
      { icon: Blocks, title: 'Mais 15 ferramentas', text: 'Trello, Pipedrive, Omie, Brevo, Klaviyo, Metricool, Zapier, Make e outras. Você entra com a sua conta, sem criar chave.' },
    ],
  },
  {
    id: '2026-12-equipe-no-mais', date: 'Também em dezembro',
    items: [
      { icon: UsersRound, title: 'Crie uma equipe inteira pelo +', text: 'Escolha um espaço, conte o que a equipe vai fazer e receba os bots prontos para aquele trabalho.', action: 'team', label: 'Criar equipe' },
      { icon: Building2, title: 'Produto, serviço ou os dois', text: 'Diga na ficha o que a empresa vende. Os bots falam de orçamento e horário com quem presta serviço, e de entrega e troca com quem vende produto.', action: 'card', label: 'Abrir ficha', adminOnly: true },
      { icon: MessageCircle, title: 'WhatsApp com passo a passo', text: 'Antes do QR code, veja qual número usar e o que a IA lê. Depois de conectar, o app confere e mostra que deu certo.' },
      { icon: House, title: 'Lateral mais limpa', text: 'Hoje, Aprovações e a troca de espaço agora ficam no menu do seu nome. O número amarelo mostra o que espera o seu OK.' },
    ],
  },
  {
    id: '2026-12-automatico', date: 'Também em dezembro',
    items: [
      { icon: Sparkles, title: 'O nível certo a cada mensagem', text: 'No Automático, o bot usa o Rápido no simples e o Avançado em análises e documentos. Dá para fixar um nível no alto da conversa.' },
      { icon: UsersRound, title: 'Equipe feita para lojas', text: 'Lia atende, Téo recupera vendas paradas e Bia cuida dos pedidos até a entrega. Nada sai sem o seu OK.', action: 'team', label: 'Montar equipe' },
    ],
  },
  {
    id: '2026-12-hoje', date: 'Também em dezembro',
    items: [
      { icon: House, title: 'O dia em uma tela', text: 'Quantas conversas esperam, o que falta aprovar e o que a equipe já fez.', action: 'today', label: 'Abrir Hoje' },
      { icon: Plug, title: 'Aviso quando o WhatsApp cair', text: 'O ZaiZai confere a conexão de hora em hora, das 8h às 20h, e te chama para ler o QR code.' },
      { icon: InboxIcon, title: 'Rotinas e vigias na caixa de aprovações', text: 'O que o bot sugere fazer sozinho também espera o seu OK na mesma fila.', action: 'approvals', label: 'Ver aprovações' },
    ],
  },
  {
    id: '2026-12-aprovacoes', date: 'Também em dezembro',
    items: [
      { icon: InboxIcon, title: 'Aprovações em um lugar só', text: 'Tudo que seus bots prepararam e espera o seu OK, dos seus bots e dos espaços. Aprove, edite ou recuse sem abrir cada conversa.', action: 'approvals', label: 'Ver aprovações' },
      { icon: BellRing, title: 'Aviso que abre no pedido certo', text: 'Bot parado avisa na hora. O que pode esperar chega junto, no máximo a cada 30 minutos.' },
    ],
  },
  {
    id: '2026-12-equipe', date: 'Também em dezembro',
    items: [
      { icon: UsersRound, title: 'Espaços de trabalho', text: 'Copie ou mova um bot para um espaço, chame colegas e atendam juntos, na mesma conversa.', action: 'spaces', label: 'Criar um espaço' },
      { icon: Sparkles, title: 'Equipe pronta', text: 'Três bots prontos para o seu ramo, criados de uma vez.', action: 'team', label: 'Montar equipe' },
      { icon: Building2, title: 'Ficha da empresa', text: 'Preços, horários, entrega e pagamento em um lugar só. Mudou ali, todos os bots já respondem certo.', action: 'card', label: 'Preencher ficha', adminOnly: true },
      { icon: MessageCircle, title: 'Teste com um cliente de verdade', text: 'Cole uma mensagem que você recebeu e veja a resposta antes de conectar o WhatsApp. Nada é enviado.' },
    ],
  },
]

const key = (user: User) => `zaizai-novidades:${user.person_id ?? user.id}`
export const hasNews = (user: User) => localStorage.getItem(key(user)) !== editions[0].id
export const markNewsSeen = (user: User) => localStorage.setItem(key(user), editions[0].id)

export function NewsDialog({ user, onClose, onAction }: { user: User; onClose: () => void; onAction: (action: NewsAction) => void }) {
  return <Modal label="Novidades" className="news-dialog" onClose={onClose}>
    <header><h2>Novidades</h2><button type="button" className="icon-button" aria-label="Fechar novidades" onClick={onClose}><X size={18} /></button></header>
    {editions.map(edition => <section key={edition.id} aria-label={edition.date}>
      <p className="news-date">{edition.date}</p>
      <ul>{edition.items.map(({ icon: Icon, ...item }) => {
        // Criar equipe é para os bots da própria pessoa; a ficha, só para quem administra a empresa.
        const allowed = item.action && !(item.adminOnly && user.role !== 'admin') && !(item.action === 'team' && user.space)
        return <li key={item.title}><span className="news-icon"><Icon size={19} /></span>
          <div><h3>{item.title}</h3><p>{item.text}</p>
            {allowed && <button type="button" className="text-button" onClick={() => onAction(item.action!)}>{item.label}</button>}</div></li>
      })}</ul>
    </section>)}
    <div className="bot-delete-actions"><button type="button" className="primary" autoFocus onClick={onClose}>Entendi</button></div>
  </Modal>
}
