/** Goes to a page of another website. On its own, because tests can't follow the browser there. */
export function leaveTo(url: string): void {
  window.location.assign(url);
}
