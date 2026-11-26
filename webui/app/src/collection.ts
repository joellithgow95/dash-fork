import { api, describe } from "./api.ts";

export class Collection<T> {
  items: T[] = [];
  loaded = false;
  error = "";
  private latest = 0;

  constructor(
    private readonly path: () => string,
    private readonly changed: () => void,
  ) {}

  async load(): Promise<void> {
    const ticket = ++this.latest;
    try {
      const items = await api<T[]>(this.path());
      if (ticket !== this.latest) return;
      this.items = items;
      this.error = "";
    } catch (error) {
      if (ticket !== this.latest) return;
      this.error = describe(error);
    }
    this.loaded = true;
    this.changed();
  }
}
