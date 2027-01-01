<script lang="ts">
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';

	interface Named {
		id: string;
		name: string;
	}

	interface Props {
		going: Named[];
		kept: Named[];
		onfollowed: () => void;
	}

	let { going, kept, onfollowed }: Props = $props();

	const links = (files: Named[]) =>
		files.map(({ id, name }) => ({ kind: 'asset', id, name, href: `/asset/${id}`, gone: false }));

	const lists = $derived([
		{ kind: 'going', words: 'Files Sift deletes permanently', entries: links(going) },
		{ kind: 'kept', words: 'Files Sift keeps', entries: links(kept) }
	]);

	function followed(event: MouseEvent): void {
		if (event.target instanceof Element && event.target.closest('a')) onfollowed();
	}
</script>

<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events:
	nothing here is operated; a link inside shuts the question it leaves. -->
<div onclick={followed}>
	<HistorySentence pieces={[]} detail={lists} />
</div>

<style>
	div {
		margin-block-end: var(--space-5);
	}
</style>
