/** "Good morning, Ada", or without the name when the OS doesn't give one. */
export function getGreeting(now = new Date()): string {
  const hour = now.getHours()
  const name = window.windowAPI?.userName
  const part =
    hour >= 5 && hour < 12
      ? 'Good morning'
      : hour >= 12 && hour < 17
        ? 'Good afternoon'
        : 'Good evening'
  return name ? `${part}, ${name}` : part
}
