# Melhor captor e hunts favoritas (épico E, parte 2)

Data: 01/12/2026. Frente 5 do backlog de 26/11 ("Transparência dos cálculos").

## Melhor captor na Pokédex (E3)

Ao abrir uma espécie na Pokédex (conta de farm escolhida), o bloco "Melhor captor" tem um botão **Calcular**. Ele
manda o comando `captor.rank` (`{species_id}`). O worker:

1. escolhe a hunt onde a espécie é a principal: a de nível mais alto já liberada para o treinador (ou a mais baixa,
   marcada como trancada, se nenhuma estiver liberada);
2. pega os pokémon da conta que o jogo mandou no `estado.pokemons` (equipe, Depot e Coleção), a equipe primeiro e
   depois os de nível mais alto, até 30 (repetidos de mesma espécie, nível, qualidade, potência e shiny contam uma
   vez);
3. simula a hunt para cada um com o simulador de combate (`model/captor.py`): tempo médio de luta por selvagem
   (sem a caminhada), abates/h com o ritmo das ondas, dano sofrido por hora e o golpe de mais dano contra o
   selvagem (tipo e efetividade);
4. devolve os 10 mais rápidos no `result` do comando. Nada mais é gravado.

A bola só vai no selvagem derrubado, então quem derruba mais rápido tenta mais vezes por hora. O simulador já conta
tipos, golpes, recargas, potência, shiny, o dia sazonal e o Shield do Novato
([etiquetas-de-bonus.md](etiquetas-de-bonus.md)).

O bloco também mostra a chance de cada faixa de qualidade (t1 a t5) de um nascimento, pelos cortes de percentil do
jogo: 44%, 30%, 20%, 5% e 1%. A bola não muda a faixa.

## Hunts favoritas (E4)

Na troca de hunt (card "Fazendo agora"), cada hunt tem uma estrela. As favoritas aparecem em cima como botões: um
toque manda `hunt.select` pelo prazo escolhido ("Hunt manual"). Ficam na tabela `hunt_favorites` (conta, slug), que
o painel grava e apaga direto com o RLS do dono, como `protected_pokemon`. Cresce com as marcas: alguns KB.
