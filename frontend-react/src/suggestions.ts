import { CodeXml, Wallet, Users, Monitor, ReceiptText } from 'lucide-react'

// Public questions copied from evaluation/golden_dataset.json. No answer key is bundled.
export const suggestions = [
  { id: 'Q001', label: 'Engineering', icon: CodeXml,
    question: 'Who can propose reverting a merge request at GitLab?' },
  { id: 'Q017', label: 'Finance', icon: Wallet,
    question: 'What happens if an employee submits an expense claim more than 90 days after purchase?' },
  { id: 'Q021', label: 'Human resources', icon: Users,
    question: 'How much notice should I give for three days of planned PTO?' },
  { id: 'Q031', label: 'IT support', icon: Monitor,
    question: 'How should a team member contact the IT helpdesk?' },
  { id: 'Q043', label: 'Accounts', icon: ReceiptText,
    question: 'What should an employee attach if a receipt is missing?' },
]
