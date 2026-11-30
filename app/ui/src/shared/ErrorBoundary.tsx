import { Component, type ErrorInfo, type ReactNode } from 'react'
import { reportFailure } from './diagnostics'

interface State {
  error: Error | null
}

/** Evita la pantalla en blanco: si una vista falla al dibujarse, muestra el motivo y permite reintentar. */
export class ErrorBoundary extends Component<{ children: ReactNode; label?: string }, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Error de interfaz', error, info.componentStack)
    reportFailure({
      source: 'ui',
      message: `${error.name}: ${error.message}`,
      code: 'ui.render_crashed',
      stack: error.stack,
      context: { vista: this.props.label ?? 'interfaz', componentStack: (info.componentStack ?? '').split('\n').slice(0, 8).join(' | ') },
    })
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children
    return (
      <div className="banner error" role="alert" style={{ margin: 16 }}>
        <strong>{this.props.label ?? 'Esta parte de la interfaz'} dejó de funcionar.</strong>
        <p className="small">{this.state.error.message}</p>
        <p className="small muted">
          Tu proyecto está a salvo: cada cambio se guarda al instante. El fallo quedó registrado (Diagnóstico → Fallos y prueba) con su causa.
        </p>
        <button onClick={() => this.setState({ error: null })}>Reintentar</button>{' '}
        <button onClick={() => location.reload()}>Recargar la aplicación</button>
      </div>
    )
  }
}
