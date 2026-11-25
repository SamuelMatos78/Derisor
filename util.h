#ifndef LIST_H
#define LIST_H

#include <stddef.h> // size_t

typedef struct Node {

    void *data;
    struct Node *next;

} Node;

typedef struct {

    Node *start;
    int lenght;

} List;


// Inicializa a lista
void ini(List *list);


// Adiciona uma CÓPIA do objeto
void add(List *list, const void *data, size_t size);


// Retorna ponteiro para o objeto
void *get(const List *list, int index);


// Remove objeto pelo índice
void remove_at(List *list, int index);


// Retorna tamanho da lista
int tam(const List *list);


// Libera a lista inteira
void clear(List *list);


#endif
