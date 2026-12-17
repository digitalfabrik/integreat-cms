const HTTP_STATUS_SERVER_ERROR = 500;

/**
 * Fetch a resource and retry the request if it fails with a server error (5xx) or a network error.
 * This is useful for requests which might time out on the first attempt, e.g. because Matomo
 * needs to compute and cache partial results first.
 *
 * Client errors (4xx) are not retried, because repeating the same request would not change the result.
 *
 * @param input The resource to fetch
 * @param init The request options
 * @param retries The number of additional attempts after the first one failed
 * @returns The response of the last attempt
 */
export const fetchWithRetry = async (input: RequestInfo | URL, init?: RequestInit, retries = 1): Promise<Response> => {
    try {
        const response = await fetch(input, init);
        if (response.status < HTTP_STATUS_SERVER_ERROR || retries <= 0) {
            return response;
        }
        console.warn(`Request failed with status ${response.status}, retrying...`);
    } catch (error) {
        if (retries <= 0) {
            throw error;
        }
        console.warn("Network error during fetch, retrying...", error);
    }
    return fetchWithRetry(input, init, retries - 1);
};
