import { LockKeyhole, Phone, QrCode } from 'lucide-react'
import { Modal } from './Spaces'

/** Antes do QR code: qual número usar, o que ter na mão e o que o bot passa a ver. */
export function WhatsAppPrep({ name, onOpen, onClose }: { name: string; onOpen: () => void; onClose: () => void }) {
  return <Modal label="Antes de conectar o WhatsApp" onClose={onClose}>
    <header><h2>Antes de conectar o WhatsApp</h2></header>
    <ul className="whatsapp-prep">
      <li><Phone size={18} /><div><strong>Use o número da empresa</strong>
        <p>{name} consegue ler todas as conversas do número conectado. Evite o seu pessoal.</p></div></li>
      <li><QrCode size={18} /><div><strong>Tenha o celular desse número na mão</strong>
        <p>No WhatsApp, abra <b>Aparelhos conectados</b> → <b>Conectar aparelho</b> e aponte a câmera para o código. Ocupa uma das 4 vagas de aparelhos.</p>
        <p>Está lendo isto nesse mesmo celular? Abra o ZaiZai em um computador: a câmera precisa ver o código em outra tela.</p></div></li>
      <li><LockKeyhole size={18} /><div><strong>Saiba o que é lido</strong>
        <p>O login fica só no navegador de {name}. As conversas que o bot abre vão para a IA escrever os rascunhos, e podem ter dados pessoais dos seus clientes (LGPD). Para desligar, remova o aparelho no celular.</p></div></li>
    </ul>
    <div className="bot-delete-actions"><button type="button" className="secondary" onClick={onClose}>Agora não</button>
      <button type="button" className="primary" onClick={onOpen}>Abrir o QR code</button></div>
  </Modal>
}
