// Solo data/pagination del backend + meta. Sin "data": backend.invalid (500).
var body = null;
try {
  body = JSON.parse(context.getVariable("response.content"));
} catch (e) {
  body = null;
}

if (body === null || typeof body !== "object" || Array.isArray(body) || !body.hasOwnProperty("data")) {
  context.setVariable("backend.invalid", "true");
} else {
  var out = { data: body.data };
  if (body.hasOwnProperty("pagination")) {
    out.pagination = body.pagination;
  }
  out.meta = {
    api: properties.api,
    environment: context.getVariable("environment.name"),
    revision: String(context.getVariable("apiproxy.revision")),
    build: properties.build,
    backend: context.getVariable("target.host"),
    correlationId: context.getVariable("correlation.id")
  };
  context.setVariable("response.content", JSON.stringify(out));
  context.setVariable("response.header.Content-Type", "application/json");
}
