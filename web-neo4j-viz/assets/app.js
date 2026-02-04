const queryEl = document.getElementById('query');
const limitEl = document.getElementById('limit');
const runButton = document.getElementById('run');
const fitButton = document.getElementById('fit');
const statusEl = document.getElementById('status');
const graphEl = document.getElementById('graph');

const examples = {
  'one-hop': `MATCH (c:Company {stock_code:'005930'})-[r:SUPPLIED_BY]->(s:Company)
RETURN c, r, s`,
  'two-hop': `MATCH p=(c:Company {stock_code:'005930'})-[:SUPPLIED_BY*1..2]->(x:Company)
RETURN p`,
  ontology: `MATCH (c:Company {stock_code:'005930'})-[:HAS_DIVISION]->(d:Division)
OPTIONAL MATCH (d)-[p:PRODUCES]->(prod:Product)
OPTIONAL MATCH (d)-[q:PROCURES]->(inp:Input)
OPTIONAL MATCH (inp)-[:USED_FOR]->(u:UseCase)
OPTIONAL MATCH (inp)-[:HAS_CATEGORY]->(cat:InputCategory)
OPTIONAL MATCH (sup:Company)-[:SUPPLIES_INPUT]->(inp)
RETURN c, d, p, prod, q, inp, u, cat, sup`,
  'input-categories': `MATCH (i:Input)-[r:HAS_CATEGORY]->(c:InputCategory)
RETURN i, r, c`,
  'news-layer': `MATCH (a:Article)-[:HAS_EVENT]->(e:NewsEvent)
OPTIONAL MATCH (e)-[m:MENTIONS]->(c:Company)
OPTIONAL MATCH (e)-[ac:ABOUT_CATEGORY]->(cat:InputCategory)
OPTIONAL MATCH (e)-[af:ABOUT_FACTOR]->(f:MacroFactor)
OPTIONAL MATCH (f)-[:APPLIES_TO]->(j:Jurisdiction)
OPTIONAL MATCH (c)-[ex:EXPOSED_TO]->(f)
RETURN a, e, m, c, ac, cat, af, f, j, ex`,
  'news-semicon-impact': `MATCH (e:NewsEvent)-[:ABOUT_CATEGORY]->(:InputCategory {id:'domain:ElectronicsSemicon'})
OPTIONAL MATCH (a:Article)-[:HAS_EVENT]->(e)
OPTIONAL MATCH (e)-[:MENTIONS]->(co:Company)
OPTIONAL MATCH (co)-[:HAS_DIVISION]->(:Division)-[:PROCURES]->(i:Input)-[:HAS_CATEGORY]->(:InputCategory {id:'domain:ElectronicsSemicon'})
OPTIONAL MATCH (sup:Company)-[:SUPPLIES_INPUT]->(i)
RETURN a, e, co, i, sup`,
  'macro-factors': `MATCH (e:NewsEvent)-[af:ABOUT_FACTOR]->(f:MacroFactor)
OPTIONAL MATCH (f)-[ap:APPLIES_TO]->(j:Jurisdiction)
OPTIONAL MATCH (co:Company)-[ex:EXPOSED_TO]->(f)
RETURN e, af, f, ap, j, co, ex`,
  'shared-supplier': `MATCH (sup:Company)<-[:SUPPLIED_BY]-(c:Company)
WITH sup, collect(DISTINCT c)[0..20] AS cs
WHERE size(cs) >= 3
UNWIND cs AS c
MATCH (c)-[:HAS_DIVISION]->(d)-[:PROCURES]->(i:Input)<-[:SUPPLIES_INPUT]-(sup)
RETURN sup, c, d, i`
};

queryEl.value = examples['one-hop'];

let network;

const networkOptions = {
  nodes: {
    shape: 'dot',
    size: 14,
    font: {
      face: 'Space Grotesk',
      color: '#e6edf7'
    },
    color: {
      border: '#2e3746',
      background: '#46c2ff'
    }
  },
  edges: {
    arrows: 'to',
    color: {
      color: '#7c8aa5',
      highlight: '#73ffa4'
    },
    smooth: {
      type: 'dynamic'
    },
    font: {
      face: 'IBM Plex Mono',
      size: 10,
      color: '#c3cfdf'
    }
  },
  physics: {
    enabled: true,
    solver: 'forceAtlas2Based',
    forceAtlas2Based: {
      gravitationalConstant: -50,
      centralGravity: 0.01,
      springLength: 90,
      springConstant: 0.08
    },
    stabilization: {
      iterations: 150
    }
  },
  interaction: {
    hover: true,
    tooltipDelay: 100
  }
};

function setStatus(message, tone = 'default') {
  statusEl.textContent = message;
  statusEl.style.color = tone === 'error' ? '#ff7b7b' : '#73ffa4';
}

function ensureLimit(query, limit) {
  if (/\blimit\b/i.test(query)) return query;
  return `${query}\nLIMIT ${limit}`;
}

async function runQuery() {
  const limit = Number.parseInt(limitEl.value, 10) || 200;
  const rawQuery = queryEl.value.trim();
  if (!rawQuery) {
    setStatus('Query is empty.', 'error');
    return;
  }

  const query = ensureLimit(rawQuery, limit);
  setStatus('Running query...');

  try {
    const res = await fetch('/api/graph', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query })
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || 'Query failed');
    }

    const nodes = new vis.DataSet(data.nodes);
    const edges = new vis.DataSet(data.edges);
    const graphData = { nodes, edges };

    if (!network) {
      network = new vis.Network(graphEl, graphData, networkOptions);
    } else {
      network.setData(graphData);
    }

    if (network) {
      network.fit({ animation: true });
    }

    setStatus(`Loaded ${data.summary.nodes} nodes / ${data.summary.edges} edges`);
  } catch (err) {
    setStatus(err.message || 'Query failed', 'error');
  }
}

runButton.addEventListener('click', runQuery);
fitButton.addEventListener('click', () => {
  if (network) network.fit({ animation: true });
});

document.querySelectorAll('.example').forEach((button) => {
  button.addEventListener('click', () => {
    const key = button.dataset.example;
    if (examples[key]) {
      queryEl.value = examples[key];
    }
  });
});

runQuery();
