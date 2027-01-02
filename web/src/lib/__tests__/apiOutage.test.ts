import assert from "node:assert/strict";
import { isGatewayOutageResponse } from "@/lib/api";

export const tests: Array<[string, () => void]> = [
  [
    "an application-answered 503 is a domain answer, not a backend outage",
    () => {
      assert.equal(isGatewayOutageResponse(503, "application/json"), false);
      assert.equal(isGatewayOutageResponse(503, "application/json; charset=utf-8"), false);
    },
  ],
  [
    "proxy-shaped failures still count as a backend outage",
    () => {
      assert.equal(isGatewayOutageResponse(503, "text/html"), true);
      assert.equal(isGatewayOutageResponse(503, null), true);
      assert.equal(isGatewayOutageResponse(502, "application/json"), true);
      assert.equal(isGatewayOutageResponse(504, null), true);
    },
  ],
  [
    "ordinary answers are not outages",
    () => {
      for (const status of [200, 201, 400, 401, 404, 422, 500]) {
        assert.equal(isGatewayOutageResponse(status, "application/json"), false, `status ${status}`);
      }
    },
  ],
];
