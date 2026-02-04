const neo4j = require('neo4j-driver');

const REQUIRED_ENV = ['NEO4J_URI', 'NEO4J_USER', 'NEO4J_PASSWORD'];
const MAX_RECORDS = Number.parseInt(process.env.MAX_RECORDS || '1000', 10);

let driver;

function getDriver() {
  if (driver) return driver;
  for (const key of REQUIRED_ENV) {
    if (!process.env[key]) {
      throw new Error(`Missing required env var: ${key}`);
    }
  }
  driver = neo4j.driver(
    process.env.NEO4J_URI,
    neo4j.auth.basic(process.env.NEO4J_USER, process.env.NEO4J_PASSWORD),
    {
      maxConnectionPoolSize: 5,
      connectionAcquisitionTimeout: 15_000
    }
  );
  return driver;
}

function isWriteQuery(query) {
  const writeClauses = [
    'CREATE',
    'MERGE',
    'DELETE',
    'SET',
    'DROP',
    'REMOVE',
    'CALL dbms',
    'CALL apoc',
    'LOAD CSV'
  ];
  const upper = query.toUpperCase();
  return writeClauses.some((clause) => upper.includes(clause));
}

function isPlainObject(value) {
  return value && typeof value === 'object' && value.constructor === Object;
}

function normalizeValue(value) {
  if (neo4j.isInt(value)) {
    return value.inSafeRange() ? value.toNumber() : value.toString();
  }
  if (Array.isArray(value)) {
    return value.map(normalizeValue);
  }
  if (isPlainObject(value)) {
    const out = {};
    for (const [key, val] of Object.entries(value)) {
      out[key] = normalizeValue(val);
    }
    return out;
  }
  return value;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function buildTitle(label, props) {
  const lines = [label];
  for (const [key, val] of Object.entries(props)) {
    lines.push(`${key}: ${JSON.stringify(val)}`);
  }
  return escapeHtml(lines.join('\n'));
}

function nodeLabel(props, labels, id) {
  return (
    props.name ||
    props.company_name ||
    props.corp_name ||
    props.stock_code ||
    props.title ||
    props.id ||
    (labels.length ? labels.join(':') : `Node ${id}`)
  );
}

function addNode(node, nodes) {
  const id = node.identity.toString();
  if (nodes.has(id)) return;
  const props = normalizeValue(node.properties || {});
  const labels = node.labels || [];
  nodes.set(id, {
    id,
    label: nodeLabel(props, labels, id),
    group: labels[0] || 'Node',
    title: buildTitle(labels.join(':'), props)
  });
}

function addEdge(rel, edges, nodes) {
  const id = rel.identity.toString();
  if (edges.has(id)) return;
  const props = normalizeValue(rel.properties || {});
  const from = rel.start.toString();
  const to = rel.end.toString();

  if (!nodes.has(from)) {
    nodes.set(from, { id: from, label: `Node ${from}`, group: 'Node' });
  }
  if (!nodes.has(to)) {
    nodes.set(to, { id: to, label: `Node ${to}`, group: 'Node' });
  }

  const label = props.item ? `${rel.type}\n${props.item}` : rel.type;
  edges.set(id, {
    id,
    from,
    to,
    label,
    title: buildTitle(rel.type, props)
  });
}

function extractGraph(value, nodes, edges) {
  if (!value) return;
  if (neo4j.isNode(value)) {
    addNode(value, nodes);
    return;
  }
  if (neo4j.isRelationship(value)) {
    addEdge(value, edges, nodes);
    return;
  }
  if (neo4j.isPath(value)) {
    for (const segment of value.segments) {
      addNode(segment.start, nodes);
      addNode(segment.end, nodes);
      addEdge(segment.relationship, edges, nodes);
    }
    return;
  }
  if (Array.isArray(value)) {
    for (const item of value) {
      extractGraph(item, nodes, edges);
    }
    return;
  }
  if (isPlainObject(value)) {
    for (const item of Object.values(value)) {
      extractGraph(item, nodes, edges);
    }
  }
}

async function readBody(req) {
  if (req.body) {
    return typeof req.body === 'string' ? JSON.parse(req.body) : req.body;
  }
  return new Promise((resolve, reject) => {
    let data = '';
    req.on('data', (chunk) => {
      data += chunk;
    });
    req.on('end', () => {
      if (!data) return resolve({});
      try {
        resolve(JSON.parse(data));
      } catch (err) {
        reject(err);
      }
    });
  });
}

module.exports = async (req, res) => {
  if (req.method === 'OPTIONS') {
    res.status(200).end();
    return;
  }
  if (req.method !== 'GET' && req.method !== 'POST') {
    res.status(405).json({ error: 'Method not allowed' });
    return;
  }

  let query;
  let params;

  try {
    if (req.method === 'GET') {
      query = req.query.query;
      params = req.query.params ? JSON.parse(req.query.params) : {};
    } else {
      const body = await readBody(req);
      query = body.query;
      params = body.params || {};
    }
  } catch (err) {
    res.status(400).json({ error: 'Invalid JSON payload' });
    return;
  }

  if (!query || typeof query !== 'string') {
    res.status(400).json({ error: 'Missing Cypher query' });
    return;
  }

  if (isWriteQuery(query)) {
    res.status(400).json({ error: 'Write queries are not allowed' });
    return;
  }

  let session;
  try {
    const driverInstance = getDriver();
    session = driverInstance.session({ defaultAccessMode: neo4j.session.READ });
    const result = await session.run(query, params);
    const nodes = new Map();
    const edges = new Map();
    const records = result.records.slice(0, MAX_RECORDS);

    for (const record of records) {
      for (const value of record.values()) {
        extractGraph(value, nodes, edges);
      }
    }

    res.status(200).json({
      nodes: Array.from(nodes.values()),
      edges: Array.from(edges.values()),
      summary: {
        nodes: nodes.size,
        edges: edges.size,
        records: records.length
      }
    });
  } catch (err) {
    res.status(500).json({ error: err.message || 'Query failed' });
  } finally {
    if (session) {
      try {
        await session.close();
      } catch (err) {
        // Ignore close errors
      }
    }
  }
};
