<script lang="ts">
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';

	interface Props {
		changes: number;
		onleave: () => void;
	}

	let { changes, onleave }: Props = $props();

	let asking = $state(false);
	let losing = $state(0);
	let onward: () => void = () => {};

	function leaveFor(go: () => void) {
		onward = go;
		losing = changes;
		if (losing > 0) asking = true;
		else leave();
	}

	function leave() {
		onleave();
		onward();
	}
</script>

<SettingLink section="users" before={leaveFor}>User Management</SettingLink><ConfirmDialog
	bind:open={asking}
	title="Leave without saving your sharing changes?"
	consequence={losing === 1
		? "You have 1 unsaved change. If you leave now, you'll lose it."
		: `You have ${losing.toLocaleString()} unsaved changes. If you leave now, you'll lose them.`}
	confirmLabel="Leave"
	onconfirm={leave}
/>
