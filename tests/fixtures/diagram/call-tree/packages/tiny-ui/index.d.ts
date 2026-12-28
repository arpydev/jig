type Component<P> = (props: P) => unknown;
export declare const Card: Component<{ children?: unknown }> & { Section: Component<{ children?: unknown }> };
export declare const Text: Component<{ children?: unknown }>;
export interface Tab {
  Panel: Component<object>;
}
