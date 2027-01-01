<script lang="ts">
	import { onMount } from 'svelte';
	import DropOffer from '$lib/components/common/DropOffer.svelte';
	import { carriesALink, overADropZone, readLink } from '$lib/components/common/drag-assign.svelte';
	import { dropOffer, fetchOnto, type AimedAt } from '$lib/library/aimed-drop.svelte';
	import { aimPageAt } from '$lib/components/entity/aimed-page.svelte';
	import { session } from '$lib/shell/session.svelte';

	interface Props {
		kind: AimedAt;
		id: string;
		name: string;
	}

	let { kind, id, name }: Props = $props();

	$effect(() => {
		if (!session.isAdmin) return;
		aimPageAt({ kind, id, name });
		return () => aimPageAt(null);
	});

	let depth = $state(0);
	let taking = $state(false);
	const over = $derived(depth > 0 && taking);

	function wouldTakeIt(event: DragEvent): boolean {
		return session.isAdmin && carriesALink(event) && !overADropZone(event);
	}

	function enter(event: DragEvent) {
		depth += 1;
		taking = wouldTakeIt(event);
	}

	function leave() {
		depth = Math.max(0, depth - 1);
	}

	function over_(event: DragEvent) {
		taking = wouldTakeIt(event);
		if (!over) return;
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'link';
	}

	// quirk: A drag that ends outside the window fires no dragleave to match its dragenter
	function ended() {
		depth = 0;
		taking = false;
	}

	function dropped(event: DragEvent) {
		const mine = over && wouldTakeIt(event);
		ended();
		if (!mine) return;
		const url = readLink(event);
		if (!url) return;
		event.preventDefault();
		void fetchOnto(url, kind, id, name);
	}

	onMount(() => {
		window.addEventListener('dragenter', enter, true);
		window.addEventListener('dragleave', leave, true);
		window.addEventListener('dragover', over_, true);
		window.addEventListener('drop', dropped, true);
		window.addEventListener('dragend', ended, true);
		return () => {
			window.removeEventListener('dragenter', enter, true);
			window.removeEventListener('dragleave', leave, true);
			window.removeEventListener('dragover', over_, true);
			window.removeEventListener('drop', dropped, true);
			window.removeEventListener('dragend', ended, true);
		};
	});
</script>

<DropOffer shown={over} words={dropOffer(kind, name)} />
