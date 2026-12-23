import { workspaceConfigured } from '@/lib/session'
import Login from './Login'

export default function LoginPage() {
  return <Login available={workspaceConfigured()} />
}
