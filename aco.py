"""
aco.py
-------
Karinca Kolonisi Algoritmasi (Ant Colony Optimization - ACO) ile asimetrik
gezgin satici problemi (depo -> N nokta -> depo) cozumu.

Bu dosyada ACO, hazir bir kutuphane KULLANILMADAN, sadece NumPy ile sifirdan
yazilmistir. Algoritmanin calisma mantigi kisaca:

1) Her kenar (i -> j) icin bir feromon izi (tau) ve bir sezgisel deger (eta) tutulur.
2) Her karinca depodan baslayip, feromon ve sezgisel bilgiye gore olasiliksal
   olarak bir sonraki noktayi secerek tum noktalari bir kez gezer, sonra depoya doner.
3) Kisa tur atan karincalar gectikleri kenarlara daha fazla feromon birakir
   (pheromone update); tum feromonlar zamanla biraz buharlasir (evaporation).
4) Bu dongu n_iterations kadar tekrarlanir; feromon haritasi gittikce iyi
   rotalari "on plana cikarir" ve algoritma dusuk maliyetli bir rotaya yakinsar.
"""

import numpy as np


class AntColonyOptimizer:
    """
    Parametreler
    ------------
    cost_matrix : np.ndarray, shape (n, n)
        Noktalar arasi maliyet matrisi (mesafe ya da sure, secime gore).
        ASIMETRIK olabilir: cost_matrix[i, j] != cost_matrix[j, i] olabilir
        (A->B suresi B->A suresinden farkli olabilir - gercek trafikte boyledir).
    depot_index : int
        Depo (baslangic/bitis) noktasinin matris icindeki indeksi (varsayilan 0).
    n_ants : int
        Her iterasyonda tur atan karinca sayisi.
    n_iterations : int
        Toplam iterasyon (tekrar) sayisi.
    alpha : float
        Feromon izinin etkisini belirleyen katsayi (tau^alpha).
    beta : float
        Sezgisel bilginin (yakinlik) etkisini belirleyen katsayi (eta^beta).
    rho : float
        Buharlasma orani (0-1 arasi). Her iterasyonda feromonun ne kadarinin
        "silinecegini" belirler: tau <- (1 - rho) * tau
    Q : float
        Feromon biriktirme katsayisi. Bir karincanin kendi gectigi kenarlara
        birakacagi feromon miktari: delta_tau = Q / tur_maliyeti
    seed : int veya None
        NumPy rastgele sayi ureticisi icin tohum (sonuclari tekrarlanabilir
        kilmak icin; None birakilirsa her calistirmada farkli sonuc cikabilir).
    """

    def __init__(self, cost_matrix, depot_index=0, n_ants=20, n_iterations=100,
                 alpha=1.0, beta=3.0, rho=0.3, Q=100.0, seed=None):
        self.cost_matrix = np.array(cost_matrix, dtype=float)
        self.n = self.cost_matrix.shape[0]
        self.depot_index = depot_index
        self.n_ants = n_ants
        self.n_iterations = n_iterations
        self.alpha = alpha
        self.beta = beta
        self.rho = rho
        self.Q = Q
        self.rng = np.random.default_rng(seed)

        # ---- Feromon matrisi (tau): baslangic degeri ----
        # Tum kenarlara ayni (1.0) baslangic feromonu veriyoruz; boylece ilk
        # iterasyonda hicbir kenar feromon acisindan diger kenarlardan "daha
        # cazip" gorunmez, ilk secimler sadece sezgisel bilgiye (eta) gore
        # yapilir. Iterasyonlar ilerledikce bu matris, iyi rotalarin
        # kenarlarinda daha yuksek deger alacak sekilde guncellenecek.
        self.tau = np.ones((self.n, self.n))

        # ---- Sezgisel bilgi (heuristic): eta = 1 / maliyet ----
        # Maliyeti (mesafe/sure) kucuk olan kenarlar daha "cazip" (eta buyuk)
        # olur -> karinca yakin/hizli noktalara gitmeye daha istekli olur.
        # Kendine giden kenar (i == i) ve ulasilamaz kenarlar (maliyet = inf)
        # icin eta = 0 yapiyoruz ki algoritma bu kenarlari hic secmesin ve
        # 0'a bolme hatasi olusmasin.
        with np.errstate(divide="ignore", invalid="ignore"):
            self.eta = np.where(self.cost_matrix > 0, 1.0 / self.cost_matrix, 0.0)
        self.eta = np.nan_to_num(self.eta, nan=0.0, posinf=0.0)
        np.fill_diagonal(self.eta, 0.0)

        # Her iterasyonun o ana kadarki en iyi (en kucuk) maliyetini tutan liste.
        # Bu liste, raporda/arayuzde "iterasyona gore en iyi maliyet" grafiginde kullanilir.
        self.history = []

        self.best_tour = None
        self.best_cost = np.inf

    def _select_next_city(self, current_city, visited_mask):
        """
        Olasiliksal gecis kurali (roulette-wheel secim):

            P_ij  =  (tau_ij ^ alpha) * (eta_ij ^ beta)  /  sum_k (tau_ik ^ alpha) * (eta_ik ^ beta)

        current_city'den gidilebilecek (henuz ziyaret edilmemis) her sehir j
        icin bu agirlik hesaplanir, agirliklar toplamina bolunerek bir olasilik
        dagilimi elde edilir ve bu dagilima gore rastgele bir sehir secilir.
        Feromonu ve sezgisel degeri birlikte yuksek olan kenarlar daha sik
        secilir, ama hicbir zaman kesin olarak secilmez; bu da algoritmanin
        "kesif / somuru" (exploration / exploitation) dengesini saglar.
        """
        weights = (self.tau[current_city] ** self.alpha) * (self.eta[current_city] ** self.beta)
        weights = weights * (~visited_mask)  # ziyaret edilmis sehirleri aday olmaktan cikar

        total = weights.sum()
        if total <= 0:
            # Normalde olmamasi gereken bir durum (en az bir ziyaret edilmemis
            # sehir vardir), ama guvenlik amacli: kalan sehirler arasindan
            # esit olasilikla sec.
            candidates = np.where(~visited_mask)[0]
            return int(self.rng.choice(candidates))

        probabilities = weights / total
        return int(self.rng.choice(self.n, p=probabilities))

    def _construct_tour(self):
        """
        Bir karincanin depo -> (tum mahalleler, her biri bir kez) -> depo
        seklinde KAPALI bir tur olusturmasi.
        Donus degeri sehir indekslerinin sirali listesidir, orn: [0, 4, 2, 7, ..., 9, 0]
        """
        visited_mask = np.zeros(self.n, dtype=bool)
        tour = [self.depot_index]
        visited_mask[self.depot_index] = True

        current = self.depot_index
        for _ in range(self.n - 1):
            next_city = self._select_next_city(current, visited_mask)
            tour.append(next_city)
            visited_mask[next_city] = True
            current = next_city

        tour.append(self.depot_index)  # depoya donus -> kapali tur
        return tour

    def _tour_cost(self, tour):
        """
        Bir turun toplam maliyetini hesaplar. Matris ASIMETRIK oldugu icin
        her adimda YON onemlidir: cost_matrix[i, j], cost_matrix[j, i] ile
        AYNI OLMAK ZORUNDA DEGILDIR (orn. tek yonlu yollar, trafik farki A->B
        ile B->A yonunde farkli surebilir).
        """
        cost = 0.0
        for i in range(len(tour) - 1):
            cost += self.cost_matrix[tour[i], tour[i + 1]]
        return cost

    def _update_pheromones(self, tours, costs):
        """
        Feromon guncellemesi iki asamada yapilir:

        1) Buharlasma (evaporation):   tau <- (1 - rho) * tau
           Zamanla tum kenarlardaki feromon biraz azalir; boylece algoritma
           erken bulunan "orta kaliteli" bir rotada SIKISIP KALMAZ, farkli
           rotalari da denemeye devam eder (kesif yetenegini korur).

        2) Biriktirme (deposit): her karinca kendi gectigi her kenara
               delta_tau = Q / tur_maliyeti
           kadar feromon ekler. Kisa/hizli tur atan karincalar (kucuk maliyet)
           kendi kenarlarina DAHA FAZLA feromon birakir -> bir sonraki
           iterasyonda o kenarlar diger karincalar icin daha cazip olur.
        """
        self.tau *= (1.0 - self.rho)

        for tour, cost in zip(tours, costs):
            if cost <= 0 or not np.isfinite(cost):
                continue  # gecersiz/olcusuz bir tur varsa feromon birakma
            deposit = self.Q / cost
            for i in range(len(tour) - 1):
                self.tau[tour[i], tour[i + 1]] += deposit

    def run(self):
        """
        Ana ACO dongusu:
          her iterasyonda:
            1) n_ants karinca birer tur olustursun (construct_tour)
            2) her turun maliyeti hesaplansin (tour_cost)
            3) global en iyi tur/maliyet guncellensin
            4) feromon matrisi guncellensin (buharlasma + biriktirme)
            5) bu ana kadarki en iyi maliyet history listesine eklensin

        Donus: (best_tour, best_cost, history)
          best_tour : en iyi bulunan rota (sehir indeksleri listesi, depo..depo)
          best_cost : bu rotanin toplam maliyeti
          history   : her iterasyondaki "o ana kadarki en iyi maliyet" listesi
                      (yakinsama grafigi icin kullanilir)
        """
        for _ in range(self.n_iterations):
            tours = [self._construct_tour() for _ in range(self.n_ants)]
            costs = [self._tour_cost(t) for t in tours]

            iteration_best_idx = int(np.argmin(costs))
            iteration_best_cost = costs[iteration_best_idx]

            if iteration_best_cost < self.best_cost:
                self.best_cost = iteration_best_cost
                self.best_tour = tours[iteration_best_idx]

            self._update_pheromones(tours, costs)
            self.history.append(self.best_cost)

        return self.best_tour, self.best_cost, self.history
