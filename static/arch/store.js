// Reactive state store for AnY Engineering Space.

export function createArchStore() {
  const listeners = new Set();
  const state = {
    open: false,
    loading: false,
    error: '',
    banner: '',
    projects: [],
    projectId: '',
    workdir: '',
    parentId: null,
    mode: 'arch',
    visibleRoles: ['source'],
    query: '',
    graph: null,
    selectedIds: new Set(),
    detail: null,
    reverseFocusId: null,
    reverseData: null,
    connectFromId: null,
    expandedHubs: new Set(),
    viewport: { x: 0, y: 0, scale: 1.0 },
  };

  function emit() {
    for (const fn of listeners) {
      try {
        fn(state);
      } catch (_err) {
        // Isolate subscriber errors
      }
    }
  }

  function update(patch) {
    Object.assign(state, patch);
    emit();
  }

  function subscribe(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  }

  return { state, update, emit, subscribe };
}
