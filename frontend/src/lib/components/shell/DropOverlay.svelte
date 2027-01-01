<script lang="ts">
	/* NOT ON THE GALLERY: it draws nothing until something is dragged over the WINDOW, which it listens for globally; a second one would answer the same drag. */

	import { capture } from '$lib/capture/capture.svelte';
	import { draggingOut } from '$lib/capture/copy-out';
	import DropOffer from '$lib/components/common/DropOffer.svelte';
	import { ASSIGN_TYPE, overADropZone } from '$lib/components/common/drag-assign.svelte';
	import { dragBeganInside } from '$lib/components/common/drag-origin.svelte';
	import { pageAim } from '$lib/components/entity/aimed-page.svelte';
	import { onMount } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';

	const ADMINS_ONLY = 'Only admins can add files to this library';

	let depth = $state(0);
	let offering = $state(false);
	const active = $derived(depth > 0 && offering);

	// quirk: A drag that ends outside the window fires dragend but never the matching dragleave
	function ended() {
		depth = 0;
		offering = false;
	}

	function aimedAtAPage(event: DragEvent): boolean {
		if (pageAim() === null) return false;
		return !(event.dataTransfer?.types.includes('Files') ?? false);
	}

	// quirk: A link dragged in may be offered only as text/plain
	function draggingSomethingWeTake(event: DragEvent): boolean {
		if (dragBeganInside()) return false;
		if (aimedAtAPage(event)) return false;
		if (draggingOut()) return false;
		if (overADropZone(event)) return false;
		const types = event.dataTransfer?.types;
		if (!types) return false;
		if (types.includes(ASSIGN_TYPE)) return false;
		return (
			types.includes('Files') || types.includes('text/uri-list') || types.includes('text/plain')
		);
	}

	// quirk: A browser fires dragenter and dragleave for every element a drag crosses, not once for the window
	function enter(event: DragEvent) {
		depth += 1;
		offering = draggingSomethingWeTake(event);
	}

	function leave() {
		depth = Math.max(0, depth - 1);
	}

	function over(event: DragEvent) {
		offering = draggingSomethingWeTake(event);
		if (active) {
			event.preventDefault();
			return;
		}
		if (draggingOut()) event.preventDefault();
	}

	function drop(event: DragEvent) {
		const offering =
			active &&
			!dragBeganInside() &&
			!draggingOut() &&
			!overADropZone(event) &&
			!aimedAtAPage(event);
		ended();
		if (!offering) return;
		event.preventDefault();
		const data = event.dataTransfer;
		if (!data) return;
		if (!session.isAdmin) {
			toasts.show(ADMINS_ONLY);
			return;
		}
		void capture.handleDrop(data);
	}

	onMount(() => {
		window.addEventListener('dragenter', enter, true);
		window.addEventListener('dragleave', leave, true);
		window.addEventListener('dragover', over, true);
		window.addEventListener('drop', drop, true);
		window.addEventListener('dragend', ended, true);
		return () => {
			window.removeEventListener('dragenter', enter, true);
			window.removeEventListener('dragleave', leave, true);
			window.removeEventListener('dragover', over, true);
			window.removeEventListener('drop', drop, true);
			window.removeEventListener('dragend', ended, true);
		};
	});
</script>

<DropOffer shown={active} words={session.isAdmin ? 'Drop to add' : ADMINS_ONLY} />
