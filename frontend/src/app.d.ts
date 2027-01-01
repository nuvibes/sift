declare global {
	namespace App {
		interface PageState {
			direct?: boolean;
			asset?: string;
			at?: number;
			until?: number;
			settings?: string;
		}
	}
}

export {};
