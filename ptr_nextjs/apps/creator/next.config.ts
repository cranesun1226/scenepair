import { fileURLToPath } from "node:url";
import config from "../../next.config";
const productConfig = {
  ...config,
  outputFileTracingRoot: fileURLToPath(new URL("../../", import.meta.url)),
};

export default productConfig;
