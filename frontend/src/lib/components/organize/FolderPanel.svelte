<script lang="ts">
	import FolderSuggestions from '$lib/components/suggestions/FolderSuggestions.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';

	let { onpaging }: { onpaging?: OnPaging } = $props();
</script>

<FolderSuggestions {onpaging} />
