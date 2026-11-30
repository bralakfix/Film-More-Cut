export function Chip({ text, tone }: { text: string; tone: string }) {
  return <span className={`chip ${tone}`}>{text}</span>
}
