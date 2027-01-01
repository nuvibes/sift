import { dragBeganInside } from './drag-origin.svelte';

export const ASSIGN_TYPE = 'application/x-sift-assign';

export interface AssignPayload {
	kind: string;
	ids: string[];
}

export function startAssign(event: DragEvent, payload: AssignPayload): void {
	if (!event.dataTransfer) return;
	event.dataTransfer.effectAllowed = 'link';
	event.dataTransfer.setData(ASSIGN_TYPE, JSON.stringify(payload));
}

export function readAssign(event: DragEvent): AssignPayload | null {
	const raw = event.dataTransfer?.getData(ASSIGN_TYPE);
	if (!raw) return null;
	try {
		const parsed: unknown = JSON.parse(raw);
		if (!parsed || typeof parsed !== 'object') return null;
		const { kind, ids } = parsed as Partial<AssignPayload>;
		if (typeof kind !== 'string' || !Array.isArray(ids)) return null;
		if (!ids.every((id) => typeof id === 'string' && id.length > 0)) return null;
		return { kind, ids };
	} catch {
		return null;
	}
}

export function carriesAssign(event: DragEvent, kind: string): boolean {
	const types = event.dataTransfer?.types;
	return Boolean(types && Array.from(types).includes(ASSIGN_TYPE)) && kind.length > 0;
}

export function carriesALink(event: DragEvent): boolean {
	if (dragBeganInside()) return false;
	const types = event.dataTransfer?.types;
	if (!types) return false;
	if (types.includes(ASSIGN_TYPE)) return false;
	return types.includes('text/uri-list') || types.includes('text/plain');
}

export function overADropZone(event: DragEvent): boolean {
	const target = event.target;
	if (!(target instanceof Element)) return false;
	const zone = target.closest('[data-drop-zone]');
	if (!zone) return false;
	const takes = zone.getAttribute('data-drop-zone');
	if (!takes) return true;
	return takes === 'link' ? carriesALink(event) : true;
}

export function readLink(event: DragEvent): string | null {
	const data = event.dataTransfer;
	if (!data) return null;
	const url = (data.getData('text/uri-list') || data.getData('text/plain')).trim();
	const first = url.split(/\r?\n/)[0]?.trim() ?? '';
	return first.length > 0 && !first.startsWith('#') ? first : null;
}

export interface DropTarget {
	kind: string;
	onassign?: (sourceIds: string[], targetId: string) => void;
	targetId: string;
	onlink?: (url: string, targetId: string) => void;
}

// quirk: A browser fires dragleave on a target each time a drag crosses one of its children
export function dropTarget(target: DropTarget) {
	let depth = $state(0);

	function takes(event: DragEvent): boolean {
		if (target.onassign && carriesAssign(event, target.kind)) return true;
		return Boolean(target.onlink) && carriesALink(event);
	}

	return {
		get over() {
			return depth > 0;
		},
		reset() {
			depth = 0;
		},
		get zone(): 'link' | undefined {
			return target.onlink ? 'link' : undefined;
		},
		handlers: {
			ondragenter(event: DragEvent) {
				if (!takes(event)) return;
				event.preventDefault();
				depth += 1;
			},
			ondragover(event: DragEvent) {
				if (!takes(event)) return;
				event.preventDefault();
				if (event.dataTransfer) event.dataTransfer.dropEffect = 'link';
			},
			ondragleave() {
				depth = Math.max(0, depth - 1);
			},
			ondrop(event: DragEvent) {
				depth = 0;
				const payload = readAssign(event);
				if (payload) {
					if (!target.onassign || payload.kind !== target.kind) return;
					event.preventDefault();
					target.onassign(payload.ids, target.targetId);
					return;
				}
				if (!target.onlink) return;
				const url = readLink(event);
				if (!url) return;
				event.preventDefault();
				event.stopPropagation();
				target.onlink(url, target.targetId);
			}
		}
	};
}
