<script lang="ts">
	import ShareDialog from './ShareDialog.svelte';
	import { sectionPlace } from '$lib/settings-ui/settings-path';
	import type { ShareTarget } from '$lib/library/sharing';

	interface Props {
		targets: ShareTarget[];
	}

	let { targets }: Props = $props();

	sectionPlace(() => 'User Management');
</script>

<ShareDialog open {targets} />
