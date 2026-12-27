<script lang="ts">
	/* The sharing panel opened from a settings pane, where every heading has a settings path. */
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
